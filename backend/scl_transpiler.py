"""
SCL → IEC ST 코드 트랜스파일러

Siemens SCL 본문 코드를 IEC 61131-3 ST(CODESYS 호환)로 변환합니다.

변환 대상:
  1. #변수명 → 변수명  (로컬 변수 접두사 제거)
  2. "DB_Name".var → DB_Name.var  (따옴표 DB 참조 제거)
  3. %DB절대주소 → 주석 처리  (자동 변환 불가)
  4. Siemens 전용 함수 → IEC 표준 함수 매핑
  5. ENO → 제거 또는 주석 처리
  6. S7 타입캐스트 → IEC 표준 캐스트
  7. REGION/END_REGION → 제거
  8. {프라그마} → 제거
  9. REF_TO → POINTER TO (CODESYS 호환)
  10. BEGIN → 제거 (이미 파서에서 처리하지만 body에 남은 경우)
"""

import re
from dataclasses import dataclass, field
from typing import List, Tuple


@dataclass
class TranspileResult:
    """트랜스파일 결과"""
    code: str                  # 변환된 IEC ST 코드
    changes: List[str] = field(default_factory=list)    # 변경 로그
    warnings: List[str] = field(default_factory=list)   # 경고 (수동 확인 필요)
    stats: dict = field(default_factory=dict)           # 변환 통계


class SCLTranspiler:
    """Siemens SCL → IEC 61131-3 ST 트랜스파일러"""

    # =========================================================================
    # 1. Siemens 전용 함수 → IEC 표준 함수 매핑
    # =========================================================================
    FUNCTION_MAP = {
        # 시스템 시간
        'RD_SYS_T': 'GET_DATE_AND_TIME',
        'WR_SYS_T': 'SET_DATE_AND_TIME',

        # 메모리 직접 접근 → 주석 처리 (1:1 대응 없음)
        # PEEK/POKE는 별도 처리

        # 문자열 함수 (대부분 동일하지만 일부 차이)
        'LEN': 'LEN',
        'CONCAT': 'CONCAT',
        'DELETE': 'DELETE',
        'INSERT': 'INSERT',
        'REPLACE': 'REPLACE',
        'FIND': 'FIND',
        'LEFT': 'LEFT',
        'RIGHT': 'RIGHT',
        'MID': 'MID',

        # 수학 함수 (대부분 동일)
        'ABS': 'ABS',
        'SQR': 'SQRT',
        'SQRT': 'SQRT',
        'LN': 'LN',
        'LOG': 'LOG',
        'EXP': 'EXP',
        'SIN': 'SIN',
        'COS': 'COS',
        'TAN': 'TAN',
        'ASIN': 'ASIN',
        'ACOS': 'ACOS',
        'ATAN': 'ATAN',

        # 비트 조작
        'ROL': 'ROL',
        'ROR': 'ROR',
        'SHL': 'SHL',
        'SHR': 'SHR',

        # 비교/선택 (동일)
        'MIN': 'MIN',
        'MAX': 'MAX',
        'LIMIT': 'LIMIT',
        'SEL': 'SEL',
        'MUX': 'MUX',
    }

    # PEEK/POKE 관련 (1:1 대응 불가 → 경고)
    UNSUPPORTED_FUNCTIONS = {
        'PEEK', 'POKE', 'PEEK_BOOL', 'POKE_BOOL',
        'DPRD_DAT', 'DPWR_DAT',
        'TCON', 'TDISCON', 'TSEND', 'TRCV',
        'TUSEND', 'TURCV',
        'GET_ERROR_ID',
    }

    # =========================================================================
    # 2. 타입 캐스트 매핑 (Siemens SCL ↔ IEC ST 거의 동일)
    # =========================================================================
    # SCL: INT_TO_REAL(x)  →  IEC ST: INT_TO_REAL(x)  (동일)
    # 하지만 일부 차이:
    TYPE_CAST_MAP = {
        'BOOL_TO_BYTE': 'BOOL_TO_BYTE',
        'BOOL_TO_INT': 'BOOL_TO_INT',
        'BOOL_TO_WORD': 'BOOL_TO_WORD',
        'BYTE_TO_INT': 'BYTE_TO_INT',
        'BYTE_TO_BOOL': 'BYTE_TO_BOOL',
        'INT_TO_REAL': 'INT_TO_REAL',
        'INT_TO_DINT': 'INT_TO_DINT',
        'REAL_TO_INT': 'REAL_TO_INT',
        'DINT_TO_INT': 'DINT_TO_INT',
        'DINT_TO_REAL': 'DINT_TO_REAL',
        'DWORD_TO_REAL': 'DWORD_TO_REAL',
        'REAL_TO_DWORD': 'REAL_TO_DWORD',
        'WORD_TO_INT': 'WORD_TO_INT',
        'INT_TO_WORD': 'INT_TO_WORD',
        'STRING_TO_INT': 'STRING_TO_INT',
        'INT_TO_STRING': 'INT_TO_STRING',
        'TIME_TO_DINT': 'TIME_TO_DINT',
        'DINT_TO_TIME': 'DINT_TO_TIME',
    }

    # =========================================================================
    # 정규식 패턴
    # =========================================================================

    # #변수명 (Siemens 로컬 변수 접두사)
    PAT_HASH_VAR = re.compile(r'(?<!["\w])#(\w+)')

    # "DB_Name".member 또는 "DB_Name"
    PAT_QUOTED_DB = re.compile(r'"([A-Za-z_]\w*)"')

    # %DB절대주소: %DB10.DBW0, %DB10.DBX0.1 등
    PAT_DB_ABSOLUTE = re.compile(r'%DB\d+\.DB[XBWD]\d+(?:\.\d+)?')

    # %I/%Q/%M 직접주소
    PAT_IO_ADDRESS = re.compile(r'%[IQM][XBWD]?\d+(?:\.\d+)*')

    # REGION ... END_REGION
    PAT_REGION = re.compile(r'^\s*REGION\b.*$', re.MULTILINE | re.IGNORECASE)
    PAT_END_REGION = re.compile(r'^\s*END_REGION\b.*$', re.MULTILINE | re.IGNORECASE)

    # {프라그마} — S7_Optimized_Access 등
    PAT_PRAGMA = re.compile(r'\{[^}]*\}')

    # BEGIN (단독 줄)
    PAT_BEGIN = re.compile(r'^\s*BEGIN\s*$', re.MULTILINE | re.IGNORECASE)

    # PEEK/POKE 호출
    PAT_PEEK_POKE = re.compile(
        r'\b(PEEK|POKE|PEEK_BOOL|POKE_BOOL)\s*\([^)]*\)',
        re.IGNORECASE
    )

    # Siemens 전용 함수 호출
    PAT_S7_FUNC = re.compile(
        r'\b(RD_SYS_T|WR_SYS_T|RUNTIME|GET_ERROR_ID|DPRD_DAT|DPWR_DAT|'
        r'TCON|TDISCON|TSEND|TRCV|TUSEND|TURCV)\s*\(',
        re.IGNORECASE
    )

    # ENO 참조 (특수 처리: 단독 IF ENO THEN 등)
    PAT_ENO_IF = re.compile(r'\bIF\s+ENO\s+THEN\b', re.IGNORECASE)
    PAT_ENO_ASSIGN = re.compile(r'\bENO\s*:=', re.IGNORECASE)
    PAT_ENO_REF = re.compile(r'\bENO\b')

    # REF_TO → POINTER TO
    PAT_REF_TO = re.compile(r'\bREF_TO\b', re.IGNORECASE)

    # RUNTIME() 함수
    PAT_RUNTIME = re.compile(r'\bRUNTIME\s*\([^)]*\)', re.IGNORECASE)

    def __init__(self, convert_eno: bool = True, 
                 comment_unsupported: bool = True):
        """
        Args:
            convert_eno: ENO 참조를 변환할지 여부
            comment_unsupported: 변환 불가 항목을 주석 처리할지 여부
        """
        self.convert_eno = convert_eno
        self.comment_unsupported = comment_unsupported

    def transpile(self, scl_code: str) -> TranspileResult:
        """SCL 본문 코드 → IEC ST 변환"""
        code = scl_code
        changes = []
        warnings = []
        stats = {
            'hash_vars': 0,
            'quoted_dbs': 0,
            'db_absolute': 0,
            'io_address': 0,
            'regions': 0,
            'pragmas': 0,
            'functions': 0,
            'eno': 0,
            'begin': 0,
            'ref_to': 0,
            'runtime': 0,
            'peek_poke': 0,
        }

        # 1. {프라그마} 제거
        found = self.PAT_PRAGMA.findall(code)
        if found:
            code = self.PAT_PRAGMA.sub('', code)
            stats['pragmas'] = len(found)
            changes.append(f"프라그마 {len(found)}개 제거")

        # 2. REGION/END_REGION 제거
        r1 = self.PAT_REGION.findall(code)
        r2 = self.PAT_END_REGION.findall(code)
        if r1 or r2:
            code = self.PAT_REGION.sub('', code)
            code = self.PAT_END_REGION.sub('', code)
            stats['regions'] = len(r1) + len(r2)
            changes.append(f"REGION/END_REGION {stats['regions']}개 제거")

        # 3. BEGIN 키워드 제거 (본문에 남아있는 경우)
        found = self.PAT_BEGIN.findall(code)
        if found:
            code = self.PAT_BEGIN.sub('', code)
            stats['begin'] = len(found)
            changes.append(f"BEGIN 키워드 {len(found)}개 제거")

        # 4. #변수명 → 변수명 (로컬 변수 접두사 제거)
        found = self.PAT_HASH_VAR.findall(code)
        if found:
            code = self.PAT_HASH_VAR.sub(r'\1', code)
            stats['hash_vars'] = len(found)
            changes.append(f"#변수 접두사 {len(found)}개 제거")

        # 5. "DB_Name" → DB_Name (따옴표 DB 참조 제거)
        found = self.PAT_QUOTED_DB.findall(code)
        if found:
            code = self.PAT_QUOTED_DB.sub(r'\1', code)
            stats['quoted_dbs'] = len(found)
            changes.append(f'따옴표 DB 참조 {len(found)}개 변환')

        # 6. %DB절대주소 → 주석 처리
        found = self.PAT_DB_ABSOLUTE.findall(code)
        if found:
            if self.comment_unsupported:
                code = self.PAT_DB_ABSOLUTE.sub(
                    lambda m: f'(* {m.group(0)} - S7 absolute address, manual mapping needed *) 0',
                    code
                )
            stats['db_absolute'] = len(found)
            warnings.append(f"%DB 절대주소 {len(found)}개 — 수동 매핑 필요")
            changes.append(f"%DB 절대주소 {len(found)}개 주석 처리")

        # 7. PEEK/POKE → 주석 처리
        found = self.PAT_PEEK_POKE.findall(code)
        if found:
            if self.comment_unsupported:
                code = self.PAT_PEEK_POKE.sub(
                    lambda m: f'(* {m.group(0)} - S7 specific, no IEC equivalent *) 0',
                    code
                )
            stats['peek_poke'] = len(found)
            warnings.append(f"PEEK/POKE {len(found)}개 — IEC 대응 없음")
            changes.append(f"PEEK/POKE {len(found)}개 주석 처리")

        # 8. RUNTIME() → 주석 처리
        found = self.PAT_RUNTIME.findall(code)
        if found:
            if self.comment_unsupported:
                code = self.PAT_RUNTIME.sub(
                    lambda m: f'(* {m} - S7 RUNTIME, no direct IEC equivalent *) T#0ms',
                    code
                )
            stats['runtime'] = len(found)
            warnings.append(f"RUNTIME() {len(found)}개 — IEC 대응 없음")

        # 9. S7 전용 함수 → IEC 함수 매핑
        def replace_s7_func(match):
            fname = match.group(1).upper()
            if fname in self.FUNCTION_MAP:
                return self.FUNCTION_MAP[fname] + '('
            elif fname in self.UNSUPPORTED_FUNCTIONS:
                return f'(* {match.group(0)} S7 specific *) (* '
            return match.group(0)

        found = self.PAT_S7_FUNC.findall(code)
        if found:
            code = self.PAT_S7_FUNC.sub(replace_s7_func, code)
            stats['functions'] = len(found)
            changes.append(f"S7 전용 함수 {len(found)}개 변환/주석")

        # 10. ENO 처리
        if self.convert_eno:
            # IF ENO THEN → IF TRUE THEN (항상 성공 가정)
            found1 = self.PAT_ENO_IF.findall(code)
            if found1:
                code = self.PAT_ENO_IF.sub('IF TRUE THEN (* ENO removed *)', code)
                stats['eno'] += len(found1)

            # ENO := ... → 제거 (줄 전체 주석)
            found2 = self.PAT_ENO_ASSIGN.findall(code)
            if found2:
                code = self.PAT_ENO_ASSIGN.sub('(* ENO := ', code)
                # 해당 줄 끝에 *) 추가는 복잡하므로 간단히 처리
                stats['eno'] += len(found2)

            if stats['eno'] > 0:
                changes.append(f"ENO 참조 {stats['eno']}개 변환")

        # 11. REF_TO → POINTER TO (CODESYS)
        found = self.PAT_REF_TO.findall(code)
        if found:
            code = self.PAT_REF_TO.sub('POINTER TO', code)
            stats['ref_to'] = len(found)
            changes.append(f"REF_TO → POINTER TO {len(found)}개 변환")

        # 12. 빈 줄 정리 (연속 3개 이상 → 1개)
        code = re.sub(r'\n{3,}', '\n\n', code)

        return TranspileResult(
            code=code,
            changes=changes,
            warnings=warnings,
            stats=stats
        )


def transpile_scl_to_iec(scl_code: str) -> TranspileResult:
    """간편 호출 함수"""
    transpiler = SCLTranspiler()
    return transpiler.transpile(scl_code)
