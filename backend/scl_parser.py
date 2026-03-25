"""
SCL Parser — Siemens SCL (Structured Control Language) 코드를 파싱하여 AST로 변환

지원 구문:
  - FUNCTION_BLOCK / FUNCTION / PROGRAM 선언
  - DATA_BLOCK (DB) 선언
  - TYPE / END_TYPE (UDT, STRUCT, ENUM) 선언
  - VAR_INPUT / VAR_OUTPUT / VAR / VAR_IN_OUT / VAR_TEMP 블록
  - VAR CONSTANT 블록
  - ARRAY[lo..hi] OF type
  - STRING[n] / WSTRING[n] 길이 지정
  - STRUCT / END_STRUCT 인라인 구조체
  - 다중 변수 선언 (a, b, c : INT)
  - IF / ELSIF / ELSE / END_IF
  - CASE / END_CASE
  - FOR / WHILE / REPEAT 루프
  - 할당문 (변수 := 값)
  - 함수/FB 호출 (TON, TOF 등)
  - 주석 (// 한 줄, (* 블록 *))
  - Siemens 전용 구문 제거 ({ S7_Optimized_Access := 'TRUE' })
  - REGION / END_REGION 제거
"""

import re
from dataclasses import dataclass, field
from typing import Optional


# =============================================================================
# AST 노드 정의
# =============================================================================

@dataclass
class Variable:
    """PLC 변수"""
    name: str
    data_type: str          # BOOL, INT, REAL, TON, ARRAY[1..10] OF INT, ...
    comment: str = ""       # 인라인 주석
    initial_value: str = ""
    address: str = ""       # AT %Q0.0 등
    struct_members: list = field(default_factory=list)  # STRUCT 내부 멤버


@dataclass
class VarBlock:
    """변수 선언 블록"""
    block_type: str         # INPUT, OUTPUT, LOCAL, IN_OUT, TEMP, CONSTANT
    variables: list = field(default_factory=list)


@dataclass
class UserType:
    """사용자 정의 타입 (TYPE ... END_TYPE)"""
    name: str
    type_kind: str = ""     # STRUCT, ENUM, ALIAS
    members: list = field(default_factory=list)   # STRUCT 멤버 (Variable 리스트)
    enum_values: list = field(default_factory=list)  # ENUM 값 [(name, val), ...]
    base_type: str = ""     # ALIAS의 기본 타입


@dataclass
class DataBlock:
    """Data Block (DB)"""
    name: str
    fb_type: str = ""       # 인스턴스 DB일 때 원본 FB 타입명
    variables: list = field(default_factory=list)
    body_code: str = ""


@dataclass
class POU:
    """Program Organization Unit"""
    name: str
    pou_type: str           # functionBlock, program, function
    return_type: str = ""   # FUNCTION의 반환 타입
    var_blocks: list = field(default_factory=list)
    body_code: str = ""     # ST 본문 코드
    comments: list = field(default_factory=list)


@dataclass
class ParseResult:
    """파싱 전체 결과"""
    pous: list = field(default_factory=list)
    user_types: list = field(default_factory=list)   # TYPE 정의
    data_blocks: list = field(default_factory=list)   # DATA_BLOCK 정의
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


# =============================================================================
# SCL 파서
# =============================================================================

class SCLParser:
    """Siemens SCL 코드 파서"""

    # Siemens 전용 프라그마 패턴
    SIEMENS_PRAGMA = re.compile(r'\{[^}]*\}')

    # REGION 패턴
    REGION_PATTERN = re.compile(r'^\s*#?(REGION|END_REGION)\b', re.IGNORECASE)

    # POU 선언 패턴
    POU_PATTERN = re.compile(
        r'(FUNCTION_BLOCK|FUNCTION|PROGRAM)\s+"?([A-Za-z_]\w*)"?',
        re.IGNORECASE
    )

    # FUNCTION 반환 타입 패턴
    FUNC_RETURN = re.compile(
        r'FUNCTION\s+"?[A-Za-z_]\w*"?\s*:\s*(\w+)',
        re.IGNORECASE
    )

    # TYPE 선언 패턴
    TYPE_PATTERN = re.compile(
        r'^\s*TYPE\s+"?([A-Za-z_]\w*)"?',
        re.IGNORECASE
    )
    END_TYPE_PATTERN = re.compile(r'\bEND_TYPE\b', re.IGNORECASE)

    # DATA_BLOCK 선언 패턴
    DB_PATTERN = re.compile(
        r'^\s*DATA_BLOCK\s+"?([A-Za-z_]\w*)"?',
        re.IGNORECASE
    )
    END_DB_PATTERN = re.compile(r'\bEND_DATA_BLOCK\b', re.IGNORECASE)
    DB_FB_TYPE_PATTERN = re.compile(
        r'^\s*"?([A-Za-z_]\w*)"?\s*$',
        re.IGNORECASE
    )

    # VAR 블록 패턴 — VAR_TEMP, VAR CONSTANT 추가
    VAR_BLOCK_START = re.compile(
        r'^\s*(VAR_INPUT|VAR_OUTPUT|VAR_IN_OUT|VAR_TEMP|VAR)\s*(CONSTANT)?\s*$',
        re.IGNORECASE
    )
    VAR_BLOCK_END = re.compile(r'\bEND_VAR(?:_INPUT|_OUTPUT|_IN_OUT|_TEMP)?\b', re.IGNORECASE)

    # STRUCT / END_STRUCT
    STRUCT_START = re.compile(r'^\s*STRUCT\s*$', re.IGNORECASE)
    STRUCT_END = re.compile(r'^\s*END_STRUCT\b', re.IGNORECASE)

    # ENUM 패턴 — 괄호 내 값 목록
    ENUM_INLINE = re.compile(
        r'^\s*\(([^)]+)\)\s*;?\s*$', re.IGNORECASE
    )

    # 변수 선언 패턴 — 확장: ARRAY[..] OF, STRING[n] 지원
    # name : TYPE; // comment
    # name : ARRAY[1..10] OF INT; // comment
    # name : STRING[80]; // comment
    # name : STRUCT ... END_STRUCT; 은 별도 처리
    VAR_DECL = re.compile(
        r'^\s*([A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)*)\s*'   # 변수명 (콤마 다중)
        r'(?:AT\s+(%[IQM][\w.]*)\s*)?'                      # AT 어드레스 (선택)
        r':\s*'                                              # 콜론
        r'(ARRAY\s*\[.*?\]\s*OF\s+[\w.]+'                   # ARRAY[..] OF type (점 포함)
        r'|[A-Za-z_][\w.]*(?:\s*\[\s*\d+\s*\])?'           # TYPE 또는 STRING[n] 또는 LIB.TYPE
        r')'
        r'(?:\s*:=\s*([^;]*))?'                             # 초기값 (선택)
        r'\s*;'                                              # 세미콜론
        r'(?:\s*//\s*(.*))?',                               # 주석 (선택)
        re.IGNORECASE
    )

    # STRUCT 멤버 내 변수 — STRUCT 시작 라인 감지용
    VAR_WITH_STRUCT = re.compile(
        r'^\s*([A-Za-z_]\w*)\s*:\s*STRUCT\s*$',
        re.IGNORECASE
    )

    # BEGIN/END 패턴
    BEGIN_PATTERN = re.compile(r'^\s*BEGIN\s*$', re.IGNORECASE)
    END_FB_PATTERN = re.compile(
        r'\bEND_(FUNCTION_BLOCK|FUNCTION|PROGRAM)\b',
        re.IGNORECASE
    )

    # 블록 주석 패턴
    BLOCK_COMMENT = re.compile(r'\(\*.*?\*\)', re.DOTALL)
    # 주석 전체 라인
    LINE_COMMENT_FULL = re.compile(r'^\s*//')

    def __init__(self):
        self.result = ParseResult()

    def parse(self, scl_code: str) -> ParseResult:
        """SCL 코드를 파싱하여 ParseResult 반환"""
        self.result = ParseResult()

        # 1단계: Siemens 전용 프라그마 제거
        cleaned = self._remove_siemens_pragmas(scl_code)

        # 2단계: 블록 주석을 제거하되 라인 수 보존
        cleaned = self._remove_block_comments(cleaned)

        # 3단계: REGION/END_REGION 제거
        cleaned = self._remove_regions(cleaned)

        # 4단계: TYPE 정의 추출
        cleaned = self._extract_types(cleaned)

        # 5단계: DATA_BLOCK 추출
        cleaned = self._extract_data_blocks(cleaned)

        # 6단계: POU 추출
        self._extract_pous(cleaned)

        return self.result

    def _remove_siemens_pragmas(self, code: str) -> str:
        """Siemens 전용 프라그마 { ... } 제거"""
        result = self.SIEMENS_PRAGMA.sub('', code)
        if result != code:
            self.result.warnings.append(
                "Siemens 전용 프라그마가 제거되었습니다 (예: S7_Optimized_Access)"
            )
        return result

    def _remove_block_comments(self, code: str) -> str:
        """(* ... *) 블록 주석 제거"""
        return self.BLOCK_COMMENT.sub('', code)

    def _remove_regions(self, code: str) -> str:
        """REGION / END_REGION 제거"""
        lines = code.split('\n')
        result = []
        found = False
        for line in lines:
            if self.REGION_PATTERN.match(line):
                found = True
                continue
            result.append(line)
        if found:
            self.result.warnings.append("REGION/END_REGION이 제거되었습니다")
        return '\n'.join(result)

    def _extract_types(self, code: str) -> str:
        """TYPE ... END_TYPE 블록 추출 (STRUCT, ENUM, ALIAS)"""
        lines = code.split('\n')
        result_lines = []
        i = 0

        while i < len(lines):
            line = lines[i]
            type_match = self.TYPE_PATTERN.match(line)

            if type_match:
                type_name = type_match.group(1)
                type_lines = []
                i += 1

                # TYPE 블록 끝까지 수집
                while i < len(lines):
                    if self.END_TYPE_PATTERN.search(lines[i]):
                        break
                    type_lines.append(lines[i].strip())
                    i += 1
                i += 1  # END_TYPE 다음

                # TYPE 내용 분석
                user_type = self._parse_type_body(type_name, type_lines)
                if user_type:
                    self.result.user_types.append(user_type)
            else:
                result_lines.append(line)
                i += 1

        return '\n'.join(result_lines)

    def _parse_type_body(self, name: str, lines: list) -> Optional[UserType]:
        """TYPE 블록 내부 파싱"""
        if not lines:
            return None

        # STRUCT 확인
        content = '\n'.join(lines)
        if re.search(r'\bSTRUCT\b', content, re.IGNORECASE):
            members = []
            in_struct = False
            for line in lines:
                stripped = line.strip()
                if re.match(r'^\s*STRUCT\s*$', stripped, re.IGNORECASE):
                    in_struct = True
                    continue
                if re.match(r'^\s*END_STRUCT\b', stripped, re.IGNORECASE):
                    break
                if in_struct:
                    var = self._parse_variable(stripped)
                    if var:
                        members.append(var)

            return UserType(name=name, type_kind="STRUCT", members=members)

        # ENUM 확인 — (val1 := 0, val2 := 1, ...)
        enum_content = ' '.join(l.strip() for l in lines)
        enum_match = re.match(r'\s*\((.+)\)\s*;?\s*$', enum_content)
        if enum_match:
            values = []
            for item in enum_match.group(1).split(','):
                item = item.strip()
                parts = re.split(r'\s*:=\s*', item)
                if len(parts) == 2:
                    values.append((parts[0].strip(), parts[1].strip()))
                else:
                    values.append((parts[0].strip(), ""))
            return UserType(name=name, type_kind="ENUM", enum_values=values)

        # ALIAS — 단순 타입 별칭
        alias_line = lines[0].strip().rstrip(';').strip()
        if alias_line:
            return UserType(name=name, type_kind="ALIAS", base_type=alias_line)

        return None

    def _extract_data_blocks(self, code: str) -> str:
        """DATA_BLOCK ... END_DATA_BLOCK 추출"""
        lines = code.split('\n')
        result_lines = []
        i = 0

        while i < len(lines):
            line = lines[i]
            db_match = self.DB_PATTERN.match(line)

            if db_match:
                db_name = db_match.group(1)
                db = DataBlock(name=db_name)
                db_lines = []
                i += 1
                in_var = False
                in_body = False
                body_lines = []

                while i < len(lines):
                    stripped = lines[i].strip()

                    if self.END_DB_PATTERN.search(stripped):
                        break

                    # FB 타입 참조 (인스턴스 DB)
                    if not in_var and not in_body and not db.fb_type:
                        fb_match = self.DB_FB_TYPE_PATTERN.match(stripped)
                        if fb_match and stripped.upper() not in ('VAR', 'BEGIN'):
                            db.fb_type = fb_match.group(1)
                            i += 1
                            continue

                    # VAR 블록
                    var_start = self.VAR_BLOCK_START.match(stripped)
                    if var_start and not in_body:
                        in_var = True
                        i += 1
                        continue

                    if in_var and self.VAR_BLOCK_END.search(stripped):
                        in_var = False
                        i += 1
                        continue

                    if in_var:
                        var = self._parse_variable(stripped)
                        if var:
                            db.variables.append(var)
                        i += 1
                        continue

                    # BEGIN
                    if self.BEGIN_PATTERN.match(stripped):
                        in_body = True
                        i += 1
                        continue

                    if in_body:
                        body_lines.append(lines[i])

                    i += 1

                if body_lines:
                    db.body_code = '\n'.join(body_lines).strip()

                i += 1  # END_DATA_BLOCK 다음
                self.result.data_blocks.append(db)
            else:
                result_lines.append(line)
                i += 1

        return '\n'.join(result_lines)

    def _extract_pous(self, code: str):
        """POU(Function Block, Function, Program) 추출"""
        lines = code.split('\n')
        i = 0

        while i < len(lines):
            line = lines[i]

            # POU 선언 찾기
            match = self.POU_PATTERN.search(line)
            if match:
                pou_keyword = match.group(1).upper()
                pou_name = match.group(2)

                # POU 타입 결정
                pou_type_map = {
                    'FUNCTION_BLOCK': 'functionBlock',
                    'FUNCTION': 'function',
                    'PROGRAM': 'program'
                }
                pou_type = pou_type_map.get(pou_keyword, 'program')

                # 반환 타입 (FUNCTION만 해당)
                return_type = ""
                if pou_keyword == 'FUNCTION':
                    ret_match = self.FUNC_RETURN.search(line)
                    if ret_match:
                        return_type = ret_match.group(1)

                pou = POU(
                    name=pou_name,
                    pou_type=pou_type,
                    return_type=return_type
                )

                # POU 내부 파싱
                i = self._parse_pou_body(lines, i + 1, pou)
                self.result.pous.append(pou)
            else:
                i += 1

    def _parse_pou_body(self, lines: list, start: int, pou: POU) -> int:
        """POU 내부(변수 선언 + 본문 코드) 파싱"""
        i = start
        in_var_block = False
        current_var_type = ""
        current_vars = []
        in_body = False
        body_lines = []
        in_struct = False
        struct_var_name = ""
        struct_members = []

        while i < len(lines):
            line = lines[i]
            stripped = line.strip()

            # END_FUNCTION_BLOCK / END_FUNCTION / END_PROGRAM
            if self.END_FB_PATTERN.search(stripped):
                # 본문 코드 저장
                if body_lines:
                    pou.body_code = self._clean_body_code('\n'.join(body_lines))
                return i + 1

            # --- STRUCT 내부 파싱 (VAR 블록 내에서 인라인 STRUCT) ---
            if in_struct:
                if self.STRUCT_END.match(stripped):
                    # STRUCT 종료 → 멤버를 가진 Variable 생성
                    current_vars.append(Variable(
                        name=struct_var_name,
                        data_type="STRUCT",
                        struct_members=list(struct_members)
                    ))
                    struct_members = []
                    in_struct = False
                    i += 1
                    continue
                else:
                    var = self._parse_variable(stripped)
                    if var:
                        struct_members.append(var)
                    i += 1
                    continue

            # VAR 블록 시작
            var_start = self.VAR_BLOCK_START.match(stripped)
            if var_start and not in_body:
                in_var_block = True
                block_keyword = var_start.group(1).upper()
                is_constant = var_start.group(2) is not None

                var_type_map = {
                    'VAR_INPUT': 'INPUT',
                    'VAR_OUTPUT': 'OUTPUT',
                    'VAR_IN_OUT': 'IN_OUT',
                    'VAR_TEMP': 'TEMP',
                    'VAR': 'CONSTANT' if is_constant else 'LOCAL'
                }
                current_var_type = var_type_map.get(block_keyword, 'LOCAL')
                current_vars = []
                i += 1
                continue

            # VAR 블록 끝
            if in_var_block and self.VAR_BLOCK_END.search(stripped):
                pou.var_blocks.append(VarBlock(
                    block_type=current_var_type,
                    variables=current_vars
                ))
                in_var_block = False
                i += 1
                continue

            # VAR 블록 내부 — 변수 선언 파싱
            if in_var_block:
                # 인라인 STRUCT 감지: "varName : STRUCT"
                struct_match = self.VAR_WITH_STRUCT.match(stripped)
                if struct_match:
                    struct_var_name = struct_match.group(1)
                    struct_members = []
                    in_struct = True
                    i += 1
                    continue

                # STRUCT 키워드만 있는 라인 (이전 라인에서 이름:타입 분리)
                if self.STRUCT_START.match(stripped):
                    i += 1
                    continue

                vars_parsed = self._parse_variable(stripped)
                if vars_parsed:
                    if isinstance(vars_parsed, list):
                        current_vars.extend(vars_parsed)
                    else:
                        current_vars.append(vars_parsed)
                i += 1
                continue

            # BEGIN 키워드 → 본문 시작
            if self.BEGIN_PATTERN.search(stripped):
                in_body = True
                i += 1
                continue

            # BEGIN 없이 END_VAR 이후 코드가 바로 시작되는 경우 (CODESYS/OSCAT 스타일)
            if not in_body and not in_var_block and stripped and not self.LINE_COMMENT_FULL.match(stripped):
                # 주석만 있는 라인이 아니고, VAR 블록 시작도 아니면 본문으로 간주
                var_start_check = self.VAR_BLOCK_START.match(stripped)
                if not var_start_check:
                    in_body = True

            # 본문 코드 수집
            if in_body:
                body_lines.append(line)

            i += 1

        # POU 끝을 못 찾은 경우 (END_FUNCTION_BLOCK 없이 파일 끝)
        if body_lines:
            pou.body_code = self._clean_body_code('\n'.join(body_lines))

        return i

    def _parse_variable(self, line: str):
        """변수 선언 한 줄 파싱 — 단일 Variable 또는 다중 Variable 리스트 반환"""
        # 빈 줄, 주석 전용 줄 스킵
        if not line or self.LINE_COMMENT_FULL.match(line):
            return None

        # 섹션 구분 주석 스킵 (===, ----)
        if line.startswith('//') and ('===' in line or '---' in line):
            return None

        match = self.VAR_DECL.match(line)
        if match:
            names_str = match.group(1)
            address = match.group(2) or ""
            data_type = match.group(3).strip()
            initial_value = (match.group(4) or "").strip()
            comment = (match.group(5) or "").strip()

            # 다중 변수 선언: a, b, c : INT
            names = [n.strip() for n in names_str.split(',')]

            if len(names) == 1:
                return Variable(
                    name=names[0],
                    data_type=data_type,
                    comment=comment,
                    initial_value=initial_value,
                    address=address
                )
            else:
                # 다중 변수 → 리스트 반환
                return [
                    Variable(
                        name=n,
                        data_type=data_type,
                        comment=comment,
                        initial_value=initial_value if idx == 0 else "",
                        address=""
                    )
                    for idx, n in enumerate(names)
                ]

        return None

    def _clean_body_code(self, code: str) -> str:
        """본문 코드 정리 — Siemens 전용 구문을 IEC 표준으로 변환"""
        # 선행/후행 공백 제거
        code = code.strip()

        # REGION/END_REGION 제거
        code = re.sub(r'^\s*#?(REGION|END_REGION)\b.*$', '', code,
                       flags=re.MULTILINE | re.IGNORECASE)

        return code
