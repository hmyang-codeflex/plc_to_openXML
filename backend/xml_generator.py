"""
PLCopen XML Generator — 파싱된 AST를 PLCopen XML TC6 v2.01 포맷으로 변환

출력 스키마: http://www.plcopen.org/xml/tc6_0201

지원:
  - POU (functionBlock, function, program)
  - DATA_BLOCK → globalVars
  - TYPE (STRUCT, ENUM, ALIAS) → dataTypes
  - ARRAY[lo..hi] OF type
  - STRING[n] / WSTRING[n]
  - 인라인 STRUCT 멤버
  - VAR_TEMP, VAR CONSTANT
  - FUNCTION returnType
"""

import re
from datetime import datetime
from lxml import etree
from scl_parser import (ParseResult, POU, VarBlock, Variable,
                         UserType, DataBlock)


# PLCopen XML TC6 v2.01 네임스페이스
PLCOPEN_NS = "http://www.plcopen.org/xml/tc6_0201"
XHTML_NS = "http://www.w3.org/1999/xhtml"

NSMAP = {
    None: PLCOPEN_NS,
    "xhtml": XHTML_NS
}

# IEC 61131-3 기본 데이터 타입
IEC_BASE_TYPES = {
    "BOOL", "BYTE", "WORD", "DWORD", "LWORD",
    "SINT", "INT", "DINT", "LINT",
    "USINT", "UINT", "UDINT", "ULINT",
    "REAL", "LREAL",
    "TIME", "DATE", "DT", "TOD",
}

# XSD에서 소문자 요소명을 사용하는 타입 (string, wstring)
# STRING[n]은 STRING_LEN_PATTERN에서 처리, 길이 없는 STRING/WSTRING도 소문자로 출력
IEC_STRING_TYPES = {"STRING": "string", "WSTRING": "wstring"}

# SCL 타입명 → XSD 요소명 매핑 (별칭)
TYPE_ALIASES = {
    "TIME_OF_DAY": "TOD",
    "DATE_AND_TIME": "DT",
}

# IEC 61131-3 표준 펑션블록 타입
IEC_FB_TYPES = {
    "TON", "TOF", "TP",             # 타이머
    "CTU", "CTD", "CTUD",           # 카운터
    "SR", "RS",                      # 플립플롭
    "R_TRIG", "F_TRIG",             # 엣지 검출
}

# ARRAY 타입 정규식: ARRAY[lo..hi] OF basetype
ARRAY_PATTERN = re.compile(
    r'ARRAY\s*\[\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*\]\s*OF\s+(.+)',
    re.IGNORECASE
)

# STRING[n] 정규식
STRING_LEN_PATTERN = re.compile(
    r'(W?STRING)\s*\[\s*(\d+)\s*\]',
    re.IGNORECASE
)


class PLCopenXMLGenerator:
    """PLCopen XML TC6 v2.01 생성기"""

    def __init__(self, company_name: str = "", product_name: str = "",
                 product_version: str = "1.0"):
        self.company_name = company_name
        self.product_name = product_name
        self.product_version = product_version

    def generate(self, parse_result: ParseResult) -> str:
        """ParseResult → PLCopen XML 문자열"""
        # FB가 있으면 PLC_PRG 래퍼 프로그램 자동 생성
        plc_prg = self._generate_plc_prg(parse_result)
        if plc_prg:
            parse_result.pous.append(plc_prg)

        root = self._create_root()
        self._add_file_header(root)
        self._add_content_header(root)
        self._add_types(root, parse_result)
        self._add_instances(root, parse_result)

        # XML 문자열 생성
        xml_str = etree.tostring(
            root,
            pretty_print=True,
            xml_declaration=True,
            encoding="utf-8"
        ).decode("utf-8")

        return xml_str

    def _create_root(self) -> etree._Element:
        """루트 <project> 요소 생성"""
        root = etree.Element("project", nsmap=NSMAP)
        return root

    def _add_file_header(self, root: etree._Element):
        """<fileHeader> 추가"""
        header = etree.SubElement(root, "fileHeader")
        header.set("companyName", self.company_name)
        header.set("productName", self.product_name)
        header.set("productVersion", self.product_version)
        header.set("creationDateTime", datetime.now().isoformat())

    def _add_content_header(self, root: etree._Element):
        """<contentHeader> 추가"""
        content = etree.SubElement(root, "contentHeader")
        content.set("name", self.product_name)

        coord = etree.SubElement(content, "coordinateInfo")
        for lang in ["fbd", "ld", "sfc"]:
            lang_elem = etree.SubElement(coord, lang)
            scaling = etree.SubElement(lang_elem, "scaling")
            scaling.set("x", "1")
            scaling.set("y", "1")

    def _add_types(self, root: etree._Element,
                   parse_result: ParseResult) -> etree._Element:
        """<types> 추가 — dataTypes + pous"""
        types_elem = etree.SubElement(root, "types")

        # dataTypes — 사용자 정의 타입 (STRUCT, ENUM, ALIAS)
        dt_elem = etree.SubElement(types_elem, "dataTypes")
        for utype in parse_result.user_types:
            self._add_user_type(dt_elem, utype)

        # POUs
        pous_elem = etree.SubElement(types_elem, "pous")
        for pou in parse_result.pous:
            self._add_pou(pous_elem, pou)

        return types_elem

    def _add_user_type(self, parent: etree._Element, utype: UserType):
        """사용자 정의 타입 추가"""
        dt = etree.SubElement(parent, "dataType")
        dt.set("name", utype.name)

        base_type = etree.SubElement(dt, "baseType")

        if utype.type_kind == "STRUCT":
            struct_elem = etree.SubElement(base_type, "struct")
            for member in utype.members:
                self._add_variable(struct_elem, member)

        elif utype.type_kind == "ENUM":
            enum_elem = etree.SubElement(base_type, "enum")
            values_elem = etree.SubElement(enum_elem, "values")
            for name, val in utype.enum_values:
                value_elem = etree.SubElement(values_elem, "value")
                value_elem.set("name", name)
                if val:
                    value_elem.set("value", val)

        elif utype.type_kind == "ALIAS":
            self._add_type_element(base_type, utype.base_type)

    def _add_pou(self, parent: etree._Element, pou: POU):
        """<pou> 추가"""
        pou_elem = etree.SubElement(parent, "pou")
        pou_elem.set("name", pou.name)
        pou_elem.set("pouType", pou.pou_type)

        # interface (변수 선언)
        interface = etree.SubElement(pou_elem, "interface")

        # FUNCTION의 반환 타입 — interface 내부의 <returnType>
        if pou.pou_type == "function" and pou.return_type:
            ret_elem = etree.SubElement(interface, "returnType")
            self._add_type_element(ret_elem, pou.return_type)

        for var_block in pou.var_blocks:
            self._add_var_block(interface, var_block)

        # body (제어 로직) — CODESYS는 body가 없으면 임포트 실패하므로 항상 생성
        self._add_body(pou_elem, pou.body_code if pou.body_code else "")

    def _add_var_block(self, interface: etree._Element, var_block: VarBlock):
        """변수 블록 추가"""
        block_tag_map = {
            "INPUT": "inputVars",
            "OUTPUT": "outputVars",
            "LOCAL": "localVars",
            "IN_OUT": "inOutVars",
            "TEMP": "tempVars",
            "CONSTANT": "localVars",
        }
        tag = block_tag_map.get(var_block.block_type, "localVars")
        block_elem = etree.SubElement(interface, tag)

        # CONSTANT 속성 추가
        if var_block.block_type == "CONSTANT":
            block_elem.set("constant", "true")

        for var in var_block.variables:
            self._add_variable(block_elem, var)

    def _add_variable(self, parent: etree._Element, var: Variable):
        """개별 변수 추가"""
        var_elem = etree.SubElement(parent, "variable")
        var_elem.set("name", var.name)

        # 어드레스 (AT %Q0.0)
        if var.address:
            var_elem.set("address", var.address)

        # 데이터 타입
        type_elem = etree.SubElement(var_elem, "type")
        self._add_type_element(type_elem, var.data_type,
                                struct_members=var.struct_members)

        # 초기값
        if var.initial_value:
            init_elem = etree.SubElement(var_elem, "initialValue")
            simple = etree.SubElement(init_elem, "simpleValue")
            simple.set("value", var.initial_value)

        # 주석(documentation)
        if var.comment:
            doc_elem = etree.SubElement(var_elem, "documentation")
            xhtml_elem = etree.SubElement(
                doc_elem,
                "{%s}p" % XHTML_NS
            )
            xhtml_elem.text = var.comment

    def _add_type_element(self, parent: etree._Element, data_type: str,
                           struct_members=None):
        """데이터 타입 → XML 요소 변환

        지원 패턴:
          - BOOL, INT 등 기본 타입 → <BOOL/>
          - TON, CTU 등 FB 타입 → <derived name="TON"/>
          - ARRAY[1..10] OF INT → <array><dimension .../><baseType><INT/></baseType></array>
          - STRING[80] → <string length="80"/>
          - STRUCT (인라인) → <struct><variable .../></struct>
          - 사용자 정의 → <derived name="..."/>
        """
        upper_type = data_type.upper().strip()

        # --- STRUCT (인라인) ---
        if upper_type == "STRUCT" and struct_members:
            struct_elem = etree.SubElement(parent, "struct")
            for member in struct_members:
                self._add_variable(struct_elem, member)
            return

        # --- ARRAY[lo..hi] OF basetype ---
        arr_match = ARRAY_PATTERN.match(data_type)
        if arr_match:
            lo = arr_match.group(1)
            hi = arr_match.group(2)
            base = arr_match.group(3).strip()

            array_elem = etree.SubElement(parent, "array")
            dim = etree.SubElement(array_elem, "dimension")
            dim.set("lower", lo)
            dim.set("upper", hi)
            base_type_elem = etree.SubElement(array_elem, "baseType")
            self._add_type_element(base_type_elem, base)
            return

        # --- STRING[n] / WSTRING[n] ---
        str_match = STRING_LEN_PATTERN.match(data_type)
        if str_match:
            str_kind = str_match.group(1).lower()
            length = str_match.group(2)
            tag = "string" if str_kind == "string" else "wstring"
            str_elem = etree.SubElement(parent, tag)
            str_elem.set("length", length)
            return

        # --- IEC 기본 타입 별칭 변환 (TIME_OF_DAY → TOD 등) ---
        if upper_type in TYPE_ALIASES:
            upper_type = TYPE_ALIASES[upper_type]

        # --- STRING / WSTRING (길이 없음) → 소문자 요소 ---
        if upper_type in IEC_STRING_TYPES:
            str_elem = etree.SubElement(parent, IEC_STRING_TYPES[upper_type])
            return

        # --- IEC 기본 타입 ---
        if upper_type in IEC_BASE_TYPES:
            etree.SubElement(parent, upper_type)
            return

        # --- IEC 표준 FB 타입 ---
        if upper_type in IEC_FB_TYPES:
            derived = etree.SubElement(parent, "derived")
            derived.set("name", upper_type)
            return

        # --- 사용자 정의 타입 ---
        derived = etree.SubElement(parent, "derived")
        derived.set("name", data_type)

    def _add_body(self, pou_elem: etree._Element, body_code: str):
        """<body> → <ST> 추가"""
        body_elem = etree.SubElement(pou_elem, "body")
        st_elem = etree.SubElement(body_elem, "ST")
        xhtml_elem = etree.SubElement(
            st_elem,
            "{%s}p" % XHTML_NS
        )
        xhtml_elem.text = body_code

    def _generate_plc_prg(self, parse_result: ParseResult) -> POU:
        """FB/PROGRAM POU들을 호출하는 래퍼 PLC_PRG 생성

        CODESYS 시뮬레이션 요건:
        - Task는 PROGRAM만 직접 호출 가능 (FB 직접 호출 불가)
        - PLC_PRG에서 FB 인스턴스를 선언하고 호출해야 함
        """
        fb_pous = [p for p in parse_result.pous
                   if p.pou_type == "functionBlock"]
        prg_pous = [p for p in parse_result.pous
                    if p.pou_type == "program" and p.name != "PLC_PRG"]

        # 이미 PLC_PRG가 존재하면 생성하지 않음
        if any(p.name == "PLC_PRG" for p in parse_result.pous):
            return None

        # FB 인스턴스 + 호출할 PROGRAM이 없으면 스킵
        if not fb_pous and not prg_pous:
            return None

        # VAR 블록: 각 FB의 인스턴스 선언
        local_vars = []
        for fb in fb_pous:
            inst_name = f"fb{fb.name.lstrip('FB_').lstrip('fb_')}"
            local_vars.append(Variable(
                name=inst_name,
                data_type=fb.name,
                comment=f"{fb.name} 인스턴스"
            ))

        var_blocks = []
        if local_vars:
            var_blocks.append(VarBlock(
                block_type="LOCAL",
                variables=local_vars
            ))

        # 본문: FB 호출 + PROGRAM 호출
        body_lines = []
        for fb in fb_pous:
            inst_name = f"fb{fb.name.lstrip('FB_').lstrip('fb_')}"
            body_lines.append(f"{inst_name}();")
        for prg in prg_pous:
            body_lines.append(f"{prg.name}();")

        body_code = "\n".join(body_lines)

        return POU(
            name="PLC_PRG",
            pou_type="program",
            var_blocks=var_blocks,
            body_code=body_code
        )

    def _add_instances(self, root: etree._Element,
                       parse_result: ParseResult):
        """<instances> 추가 — 태스크/프로그램 인스턴스 + 글로벌 변수"""
        instances = etree.SubElement(root, "instances")
        configurations = etree.SubElement(instances, "configurations")
        config = etree.SubElement(configurations, "configuration")
        config.set("name", "MainConfiguration")

        # XSD 순서: resource* → globalVars* (resource가 먼저)
        resource = etree.SubElement(config, "resource")
        resource.set("name", "MainResource")

        # 기본 태스크 (10ms 주기)
        task = etree.SubElement(resource, "task")
        task.set("name", "MainTask")
        task.set("interval", "T#10ms")
        task.set("priority", "0")

        # PLC_PRG가 있으면 Task → PLC_PRG, 없으면 개별 program POU 연결
        has_plc_prg = any(p.name == "PLC_PRG" for p in parse_result.pous)
        if has_plc_prg:
            pou_instance = etree.SubElement(task, "pouInstance")
            pou_instance.set("name", "PLC_PRG")
            pou_instance.set("typeName", "PLC_PRG")
        else:
            # program 타입만 태스크에 연결 (FB는 직접 연결 불가)
            for pou in parse_result.pous:
                if pou.pou_type == "program":
                    pou_instance = etree.SubElement(task, "pouInstance")
                    pou_instance.set("name", f"{pou.name}_Instance")
                    pou_instance.set("typeName", pou.name)

        # Data Block → globalVars (resource 뒤에 배치 — XSD 순서 준수)
        if parse_result.data_blocks:
            for db in parse_result.data_blocks:
                gv = etree.SubElement(config, "globalVars")
                gv.set("name", db.name)
                for var in db.variables:
                    self._add_variable(gv, var)


def convert_scl_to_plcopen(scl_code: str,
                            company_name: str = "",
                            product_name: str = "",
                            product_version: str = "1.0",
                            transpile_body: bool = False) -> dict:
    """
    SCL 코드 → PLCopen XML 변환 통합 함수

    Args:
        transpile_body: True면 본문 코드를 Siemens SCL → IEC ST로 변환

    Returns:
        {
            "xml": str,           # PLCopen XML 문자열
            "parse_result": dict, # 파싱 결과 요약
            "warnings": list,     # 경고 메시지
            "errors": list,       # 에러 메시지
            "transpile_changes": list,  # 트랜스파일 변경 로그
            "transpile_warnings": list  # 트랜스파일 경고
        }
    """
    from scl_parser import SCLParser

    # 1. 파싱
    parser = SCLParser()
    result = parser.parse(scl_code)

    if result.errors:
        return {
            "xml": "",
            "parse_result": _result_to_dict(result),
            "warnings": result.warnings,
            "errors": result.errors,
            "transpile_changes": [],
            "transpile_warnings": []
        }

    # 2. (선택) 본문 코드 트랜스파일: SCL → IEC ST
    transpile_changes = []
    transpile_warnings = []
    if transpile_body:
        from scl_transpiler import SCLTranspiler
        transpiler = SCLTranspiler()
        for pou in result.pous:
            if pou.body_code:
                tr = transpiler.transpile(pou.body_code)
                pou.body_code = tr.code
                transpile_changes.extend(
                    [f"[{pou.name}] {c}" for c in tr.changes]
                )
                transpile_warnings.extend(
                    [f"[{pou.name}] {w}" for w in tr.warnings]
                )

    # 3. XML 생성
    generator = PLCopenXMLGenerator(
        company_name=company_name,
        product_name=product_name,
        product_version=product_version
    )
    xml_str = generator.generate(result)

    return {
        "xml": xml_str,
        "parse_result": _result_to_dict(result),
        "warnings": result.warnings,
        "errors": result.errors,
        "transpile_changes": transpile_changes,
        "transpile_warnings": transpile_warnings
    }


def _result_to_dict(result: ParseResult) -> dict:
    """ParseResult를 JSON 직렬화 가능한 dict로 변환"""
    pous = []
    for pou in result.pous:
        var_blocks = []
        for vb in pou.var_blocks:
            variables = []
            for v in vb.variables:
                variables.append({
                    "name": v.name,
                    "data_type": v.data_type,
                    "comment": v.comment,
                    "initial_value": v.initial_value,
                    "address": v.address
                })
            var_blocks.append({
                "block_type": vb.block_type,
                "variables": variables
            })
        pous.append({
            "name": pou.name,
            "pou_type": pou.pou_type,
            "return_type": pou.return_type,
            "var_blocks": var_blocks,
            "body_code_length": len(pou.body_code),
            "body_code_preview": pou.body_code[:500] + "..." if len(pou.body_code) > 500 else pou.body_code
        })

    return {"pous": pous}
