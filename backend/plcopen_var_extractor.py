"""
PLCopen XML Variable Extractor & Mapping Candidate Analyzer

PLCopen XML 파일에서 PLC 변수를 추출하고,
URDF 매핑을 위한 후보 분류 및 키워드 분석 수행.
"""

import re
from lxml import etree
from pathlib import Path

# PLCopen TC6 v2.01 namespace
NS = {'plc': 'http://www.plcopen.org/xml/tc6_0201',
      'xhtml': 'http://www.w3.org/1999/xhtml'}

# === 산업 키워드 사전 ===
ACTUATOR_KEYWORDS = {
    # 모터/회전
    'motor':     {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '모터/회전 구동'},
    'drive':     {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '드라이브'},
    'servo':     {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '서보 모터'},
    'spindle':   {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '스핀들'},
    # 펌프/팬
    'pump':      {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '펌프 구동'},
    'fan':       {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '팬 구동'},
    'blower':    {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '블로워'},
    'compressor':{'motion': 'rotary',     'joint_type': 'continuous', 'desc': '컴프레서'},
    # 밸브/솔레노이드
    'valve':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '밸브 개폐'},
    'sol':       {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '솔레노이드'},
    'solenoid':  {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '솔레노이드'},
    # 실린더/직선
    'cylinder':  {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '실린더 신축'},
    'piston':    {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '피스톤'},
    'stopper':   {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '스토퍼 동작'},
    'pusher':    {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '푸셔 신축'},
    'slider':    {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '슬라이더'},
    # 그리퍼/클램프
    'gripper':   {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '그리퍼 개폐'},
    'clamp':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '클램프 고정'},
    'chuck':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '척 개폐'},
    # 컨베이어/벨트
    'conveyor':  {'motion': 'continuous', 'joint_type': 'continuous', 'desc': '컨베이어 구동'},
    'belt':      {'motion': 'continuous', 'joint_type': 'continuous', 'desc': '벨트 구동'},
    'roller':    {'motion': 'continuous', 'joint_type': 'continuous', 'desc': '롤러 구동'},
    'chain':     {'motion': 'continuous', 'joint_type': 'continuous', 'desc': '체인 컨베이어'},
    # 승하강
    'lift':      {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '리프트 승하강'},
    'elevator':  {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '엘리베이터'},
    'hoist':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '호이스트'},
    # 축/이동
    'axis':      {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '축 이동'},
    'table':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '테이블 이동'},
    'carriage':  {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '캐리지 이동'},
    # 열/점화
    'heat':      {'motion': 'none',       'joint_type': 'none',       'desc': '히터/가열'},
    'heater':    {'motion': 'none',       'joint_type': 'none',       'desc': '히터'},
    'cool':      {'motion': 'none',       'joint_type': 'none',       'desc': '냉각'},
    'burner':    {'motion': 'none',       'joint_type': 'none',       'desc': '버너 점화'},
    'ignit':     {'motion': 'none',       'joint_type': 'none',       'desc': '점화'},
    # 개폐
    'door':      {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '도어 개폐'},
    'gate':      {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '게이트 개폐'},
    'shutter':   {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '셔터'},
    # 로봇
    'robot':     {'motion': 'multi',      'joint_type': 'revolute',   'desc': '로봇'},
    'arm':       {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '암 회전'},
    'wrist':     {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '손목 회전'},
    'elbow':     {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '엘보 회전'},
    'shoulder':  {'motion': 'rotary',     'joint_type': 'revolute',   'desc': '어깨 회전'},
    # 동작 동사
    'run':       {'motion': 'continuous', 'joint_type': 'continuous', 'desc': '연속 운전'},
    'actuator':  {'motion': 'unknown',    'joint_type': 'unknown',    'desc': '액추에이터'},
    # 용접/가공
    'weld':      {'motion': 'none',       'joint_type': 'none',       'desc': '용접'},
    'spray':     {'motion': 'none',       'joint_type': 'none',       'desc': '스프레이'},
    'drill':     {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '드릴'},
    'mill':      {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '밀링'},
    'press':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '프레스'},
    'stamp':     {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '스탬핑'},
    'dispense':  {'motion': 'none',       'joint_type': 'none',       'desc': '디스펜싱'},
    'inject':    {'motion': 'linear',     'joint_type': 'prismatic',  'desc': '사출/주입'},
    'mix':       {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '교반/믹싱'},
    'agitator':  {'motion': 'rotary',     'joint_type': 'continuous', 'desc': '교반기'},
}

SENSOR_KEYWORDS = {
    # 일반
    'sensor':    {'type': 'generic',     'desc': '일반 센서'},
    'detect':    {'type': 'proximity',   'desc': '감지 센서'},
    'proximity': {'type': 'proximity',   'desc': '근접 센서'},
    'photo':     {'type': 'proximity',   'desc': '포토 센서'},
    # 리미트/위치
    'limit':     {'type': 'limit',       'desc': '리미트 센서'},
    'encoder':   {'type': 'encoder',     'desc': '엔코더'},
    'position':  {'type': 'position',    'desc': '위치 센서'},
    'home':      {'type': 'position',    'desc': '원점 확인'},
    'origin':    {'type': 'position',    'desc': '원점'},
    'open':      {'type': 'limit',       'desc': '열림 확인'},
    'close':     {'type': 'limit',       'desc': '닫힘 확인'},
    # 물리량
    'temp':      {'type': 'temperature', 'desc': '온도 센서'},
    'temperature': {'type': 'temperature','desc': '온도 센서'},
    'pressure':  {'type': 'pressure',    'desc': '압력 센서'},
    'level':     {'type': 'level',       'desc': '레벨 센서'},
    'flow':      {'type': 'flow',        'desc': '유량 센서'},
    'weight':    {'type': 'weight',      'desc': '중량 센서'},
    'torque':    {'type': 'torque',      'desc': '토크 센서'},
    'force':     {'type': 'force',       'desc': '힘 센서'},
    'load':      {'type': 'load',        'desc': '하중 센서'},
    'vibration': {'type': 'vibration',   'desc': '진동 센서'},
    'humidity':  {'type': 'humidity',    'desc': '습도 센서'},
    'current':   {'type': 'current',     'desc': '전류 센서'},
    'voltage':   {'type': 'voltage',     'desc': '전압 센서'},
    # 상태 피드백
    'ready':     {'type': 'status',      'desc': '준비 상태'},
    'done':      {'type': 'status',      'desc': '완료 상태'},
    'complete':  {'type': 'status',      'desc': '완료'},
    'finish':    {'type': 'status',      'desc': '완료'},
    'error':     {'type': 'alarm',       'desc': '에러/알람'},
    'alarm':     {'type': 'alarm',       'desc': '알람'},
    'fault':     {'type': 'alarm',       'desc': '결함'},
    'fail':      {'type': 'alarm',       'desc': '실패'},
    'warning':   {'type': 'alarm',       'desc': '경고'},
    # 속도/피드백 관련 (입력 센서)
    'speed':     {'type': 'speed',       'desc': '속도 센서'},
    'velocity':  {'type': 'speed',       'desc': '속도'},
    'feedback':  {'type': 'feedback',    'desc': '피드백'},
    'actual':    {'type': 'feedback',    'desc': '실측값'},
    'measured':  {'type': 'feedback',    'desc': '측정값'},
    'angle':     {'type': 'position',    'desc': '각도'},
    'rotation':  {'type': 'position',    'desc': '회전 위치'},
    'distance':  {'type': 'distance',    'desc': '거리 센서'},
}

CONTROL_KEYWORDS = {
    'start':     '시작 명령',
    'stop':      '정지 명령',
    'reset':     '리셋',
    'enable':    '인에이블',
    'disable':   '디스에이블',
    'emergency': '비상정지',
    'manual':    '수동 모드',
    'auto':      '자동 모드',
    'mode':      '모드 설정',
    'request':   '요청 신호',
    'boost':     '부스트 모드',
    'setpoint':  '설정값',
    'target':    '목표값',
    'command':   '명령',
    'select':    '선택',
    'config':    '설정',
    'param':     '파라미터',
    'jog':       '조그 운전',
    'teach':     '티칭',
    'cycle':     '사이클',
    'direction': '방향 설정',
    'forward':   '정방향',
    'reverse':   '역방향',
}

# 표시/HMI 키워드 (매핑 불필요)
INDICATOR_KEYWORDS = {
    'lamp', 'light', 'led', 'buzzer', 'horn', 'siren', 'beacon',
    'display', 'indicator', 'pilot',
}

# 비물리적 출력 키워드 (매핑 불필요)
NON_PHYSICAL_KEYWORDS = {
    'count', 'counter', 'step', 'state', 'status', 'code',
    'number', 'index', 'timer', 'flag', 'log', 'message',
}

# 약어 → 풀네임 매핑
ABBREVIATION_MAP = {
    'fwd': 'forward', 'rev': 'reverse', 'spd': 'speed',
    'pos': 'position', 'vel': 'velocity', 'dir': 'direction',
    'cmd': 'command', 'fb': 'feedback', 'act': 'actual',
    'brk': 'brake', 'enc': 'encoder', 'prox': 'proximity',
    'lim': 'limit', 'rdy': 'ready', 'err': 'error',
    'tmp': 'temp', 'prs': 'pressure', 'lvl': 'level',
    'mtr': 'motor', 'cyl': 'cylinder', 'vlv': 'valve',
    'sol': 'sol', 'conv': 'conveyor', 'grp': 'gripper',
    'clp': 'clamp', 'ht': 'heat', 'acc': 'acceleration',
    'dec': 'decel', 'trq': 'torque', 'ref': 'setpoint',
    'req': 'request', 'ack': 'done', 'hm': 'home',
    'inp': 'sensor', 'out': 'actuator', 'sts': 'status',
    'cur': 'current', 'vol': 'voltage', 'wt': 'weight',
}


def _find_first_by_localname(parent, local_name):
    """네임스페이스와 무관하게 첫 번째 하위 요소 탐색"""
    for child in parent.iter():
        if etree.QName(child.tag).localname == local_name:
            return child
    return None


def _findall_desc_by_localname(parent, local_name):
    """네임스페이스와 무관하게 모든 하위 요소 탐색"""
    return [elem for elem in parent.iter()
            if etree.QName(elem.tag).localname == local_name]


def extract_type(type_elem):
    """<type> 요소에서 타입명 추출"""
    for child in type_elem:
        tag = etree.QName(child.tag).localname
        if tag == 'derived':
            return child.get('name', 'UNKNOWN')
        if tag == 'array':
            base_type_elem = _find_first_by_localname(child, 'baseType')
            base = extract_type(base_type_elem) if base_type_elem is not None else 'UNKNOWN'
            dims = []
            for dim in _findall_desc_by_localname(child, 'dimension'):
                dims.append(f"{dim.get('lower','0')}..{dim.get('upper','?')}")
            return f"ARRAY[{','.join(dims)}] OF {base}"
        if tag == 'string':
            length = child.get('length', '80')
            return f"STRING[{length}]"
        if tag == 'wstring':
            length = child.get('length', '80')
            return f"WSTRING[{length}]"
        return tag.upper()
    return 'UNKNOWN'


def extract_variables_from_string(xml_content, filename='uploaded.xml'):
    """PLCopen XML 문자열에서 모든 변수 추출"""
    root = etree.fromstring(xml_content.encode('utf-8') if isinstance(xml_content, str) else xml_content)
    return _extract_variables_from_root(root, filename)


def extract_variables(xml_path):
    """PLCopen XML 파일에서 모든 변수 추출"""
    tree = etree.parse(str(xml_path))
    root = tree.getroot()
    return _extract_variables_from_root(root, Path(xml_path).name)


def _extract_variables_from_root(root, filename):
    """XML root에서 변수 추출 (내부 함수)"""

    result = {
        'file': filename,
        'pous': []
    }

    # 네임스페이스/벤더 확장과 무관하게 POU 탐색 (tc6_0200, tc6_0201, addData 내부 포함)
    for pou in _findall_desc_by_localname(root, 'pou'):
        pou_info = {
            'name': pou.get('name', ''),
            'type': pou.get('pouType', ''),
            'variables': {
                'inputs': [],
                'outputs': [],
                'inouts': [],
                'locals': [],
            }
        }

        section_tags = [
            ('inputs', 'inputVars'),
            ('outputs', 'outputVars'),
            ('inouts', 'inOutVars'),
            ('locals', 'localVars'),
        ]

        interface = _find_first_by_localname(pou, 'interface')
        if interface is None:
            continue

        for section_name, section_tag in section_tags:
            section_elem = _find_first_by_localname(interface, section_tag)
            if section_elem is None:
                continue
            for var_elem in _findall_desc_by_localname(section_elem, 'variable'):
                var_name = var_elem.get('name', '')
                type_elem = _find_first_by_localname(var_elem, 'type')
                var_type = extract_type(type_elem) if type_elem is not None else 'UNKNOWN'

                # 초기값
                init_elem = _find_first_by_localname(var_elem, 'simpleValue')
                init_val = init_elem.get('value') if init_elem is not None else None

                # 주석/문서
                doc_elem = _find_first_by_localname(var_elem, 'p')
                doc = doc_elem.text if doc_elem is not None else None

                pou_info['variables'][section_name].append({
                    'name': var_name,
                    'type': var_type,
                    'initial': init_val,
                    'doc': doc,
                })

        result['pous'].append(pou_info)

    return result


def _tokenize(name):
    """변수명을 토큰으로 분리 (언더스코어 + 카멜케이스)"""
    name_lower = name.lower()
    tokens = set(re.split(r'[_\s]', name_lower))
    camel_tokens = set(t.lower() for t in re.findall(r'[A-Z][a-z]*|[a-z]+', name))
    all_tokens = tokens | camel_tokens
    all_tokens.discard('')
    return all_tokens, name_lower


def _expand_abbreviations(tokens):
    """약어 토큰을 풀네임으로 확장, 원래 토큰도 유지"""
    expanded = set(tokens)
    for t in tokens:
        if t in ABBREVIATION_MAP:
            expanded.add(ABBREVIATION_MAP[t])
    return expanded


def analyze_variable_keywords(var_name, pou_name=None, doc=None):
    """변수명에서 산업 키워드 분석 (약어 확장 + POU 컨텍스트 + doc 분석)"""
    tokens, name_lower = _tokenize(var_name)
    tokens = _expand_abbreviations(tokens)

    # POU 이름에서 컨텍스트 토큰 추출 (예: FB_Motor → motor)
    pou_tokens = set()
    if pou_name:
        raw_pou, _ = _tokenize(pou_name)
        pou_tokens = _expand_abbreviations(raw_pou)
        # FB, FC, PRG 등 POU 타입 접두어 제거
        pou_tokens -= {'fb', 'fc', 'prg', 'ob', 'db'}

    # doc 문자열에서도 토큰 추출
    doc_tokens = set()
    if doc:
        raw_doc, _ = _tokenize(doc)
        doc_tokens = _expand_abbreviations(raw_doc)

    found = {
        'actuator_keywords': [],
        'sensor_keywords': [],
        'control_keywords': [],
        'indicator_keywords': [],
        'non_physical_keywords': [],
        'pou_context': [],   # POU 이름에서 얻은 컨텍스트 키워드
    }

    def _match(kw, target_tokens, target_lower):
        """토큰 단위 매칭 (단어 경계 검사)"""
        if kw in target_tokens:
            return True
        if re.search(r'(?:^|[_\s])' + re.escape(kw) + r'(?:[_\s]|$)', target_lower):
            return True
        return False

    # 변수명 + doc에서 키워드 매칭
    for kw, info in ACTUATOR_KEYWORDS.items():
        if _match(kw, tokens, name_lower):
            found['actuator_keywords'].append({'keyword': kw, 'source': 'var_name', **info})
        elif doc and _match(kw, doc_tokens, doc.lower()):
            found['actuator_keywords'].append({'keyword': kw, 'source': 'doc', **info})

    for kw, info in SENSOR_KEYWORDS.items():
        if _match(kw, tokens, name_lower):
            found['sensor_keywords'].append({'keyword': kw, 'source': 'var_name', **info})
        elif doc and _match(kw, doc_tokens, doc.lower()):
            found['sensor_keywords'].append({'keyword': kw, 'source': 'doc', **info})

    for kw, desc in CONTROL_KEYWORDS.items():
        if _match(kw, tokens, name_lower):
            found['control_keywords'].append({'keyword': kw, 'desc': desc, 'source': 'var_name'})
        elif doc and _match(kw, doc_tokens, doc.lower()):
            found['control_keywords'].append({'keyword': kw, 'desc': desc, 'source': 'doc'})

    # 인디케이터 키워드 감지
    for kw in INDICATOR_KEYWORDS:
        if _match(kw, tokens, name_lower):
            found['indicator_keywords'].append({'keyword': kw, 'source': 'var_name'})

    # 비물리적 출력 키워드 감지
    for kw in NON_PHYSICAL_KEYWORDS:
        if _match(kw, tokens, name_lower):
            found['non_physical_keywords'].append({'keyword': kw, 'source': 'var_name'})

    # POU 이름에서만 발견된 키워드를 컨텍스트로 저장
    if pou_tokens and not found['actuator_keywords'] and not found['sensor_keywords']:
        for kw, info in ACTUATOR_KEYWORDS.items():
            if kw in pou_tokens:
                found['pou_context'].append({'keyword': kw, 'source': 'pou_name', **info})
        for kw, info in SENSOR_KEYWORDS.items():
            if kw in pou_tokens:
                found['pou_context'].append({'keyword': kw, 'source': 'pou_name', **info})

    return found


# 피드백/상태 관련 센서 키워드 (출력에 있으면 ACTUATOR_FEEDBACK으로 재분류)
FEEDBACK_SENSOR_TYPES = {'status', 'feedback', 'alarm', 'speed', 'position'}


def classify_variable(var_info, direction, pou_name=None):
    """변수를 매핑 관점에서 분류 (개선된 로직)"""
    var_name = var_info['name']
    var_type = var_info['type']
    doc = var_info.get('doc')
    keywords = analyze_variable_keywords(var_name, pou_name=pou_name, doc=doc)

    has_actuator = len(keywords['actuator_keywords']) > 0
    has_sensor = len(keywords['sensor_keywords']) > 0
    has_control = len(keywords['control_keywords']) > 0
    has_indicator = len(keywords['indicator_keywords']) > 0
    has_non_physical = len(keywords['non_physical_keywords']) > 0
    has_pou_context = len(keywords['pou_context']) > 0

    # 센서 중 피드백 계열인지 확인
    sensor_is_feedback = has_sensor and all(
        kw.get('type') in FEEDBACK_SENSOR_TYPES
        for kw in keywords['sensor_keywords']
    )

    recommended_joint = None
    motion_types = []

    if direction == 'output':
        # 1) 인디케이터 (lamp, buzzer 등) → 매핑 불필요 (액추에이터 키워드 있어도 우선)
        if has_indicator:
            category = 'INDICATOR'
        # 2) 비물리적 출력 (counter, step, status 코드 등) → 매핑 불필요
        elif has_non_physical and not has_actuator:
            category = 'HMI_OUTPUT'
        # 3) 액추에이터 키워드 + 피드백 센서 키워드 (예: running, actualSpeed)
        #    → 피드백 값이지 구동 명령이 아님
        elif has_actuator and sensor_is_feedback and not has_control:
            category = 'ACTUATOR_FEEDBACK'
        # 4) 순수 센서 키워드만 있는 출력 (예: running, done, error)
        elif sensor_is_feedback and not has_actuator:
            category = 'STATUS_OUTPUT'
        # 5) 액추에이터 구동 명령
        elif has_actuator:
            category = 'ACTUATOR'
            motion_types = [kw['motion'] for kw in keywords['actuator_keywords'] if kw.get('motion') != 'none']
            joint_types = [kw['joint_type'] for kw in keywords['actuator_keywords'] if kw.get('joint_type') != 'none']
            recommended_joint = joint_types[0] if joint_types else None
        # 6) 센서 키워드가 있지만 피드백이 아닌 출력
        elif has_sensor:
            category = 'STATUS_OUTPUT'
        # 7) POU 컨텍스트 기반 추론 (변수 자체에 키워드 없음)
        elif has_pou_context:
            pou_ctx_actuator = [c for c in keywords['pou_context'] if c['keyword'] in ACTUATOR_KEYWORDS]
            if pou_ctx_actuator and var_type == 'BOOL':
                category = 'ACTUATOR'
                motion_types = [c['motion'] for c in pou_ctx_actuator if c.get('motion') != 'none']
                joint_types = [c['joint_type'] for c in pou_ctx_actuator if c.get('joint_type') != 'none']
                recommended_joint = joint_types[0] if joint_types else None
            elif pou_ctx_actuator and var_type in ('REAL', 'LREAL'):
                category = 'ACTUATOR'
                motion_types = [c['motion'] for c in pou_ctx_actuator if c.get('motion') != 'none']
                joint_types = [c['joint_type'] for c in pou_ctx_actuator if c.get('joint_type') != 'none']
                recommended_joint = joint_types[0] if joint_types else None
            else:
                category = 'UNKNOWN_OUTPUT'
        # 8) 키워드 없는 기본 분류
        elif var_type == 'BOOL':
            category = 'DIGITAL_OUTPUT'
        elif var_type in ('REAL', 'LREAL', 'INT', 'DINT', 'WORD'):
            category = 'ANALOG_OUTPUT'
        else:
            category = 'OTHER_OUTPUT'

    elif direction == 'input':
        if has_sensor:
            category = 'SENSOR'
        elif has_actuator:
            category = 'ACTUATOR_FEEDBACK'
        elif has_control:
            category = 'CONTROL_INPUT'
        elif has_pou_context:
            pou_ctx_sensor = [c for c in keywords['pou_context'] if c['keyword'] in SENSOR_KEYWORDS]
            if pou_ctx_sensor:
                category = 'SENSOR'
            else:
                category = 'CONTROL_INPUT'
        elif var_type in ('REAL', 'LREAL'):
            category = 'ANALOG_INPUT'
        elif var_type == 'BOOL':
            category = 'DIGITAL_INPUT'
        else:
            category = 'OTHER_INPUT'
    else:
        category = 'LOCAL'

    # 매핑 가능 여부 (물리적 장치 연결이 필요한 것만)
    mappable = category in (
        'ACTUATOR', 'SENSOR', 'ACTUATOR_FEEDBACK',
    )

    return {
        **var_info,
        'direction': direction,
        'category': category,
        'keywords': keywords,
        'recommended_joint_type': recommended_joint,
        'motion_types': motion_types,
        'mappable': mappable,
    }


def analyze_plcopen_for_mapping(xml_path=None, xml_content=None, filename='uploaded.xml'):
    """PLCopen XML 전체 분석: 변수 추출 + 분류 + 키워드 분석 + 코드 본문 관계 추출"""
    if xml_content:
        extracted = extract_variables_from_string(xml_content, filename)
        raw_xml = xml_content
    elif xml_path:
        extracted = extract_variables(xml_path)
        with open(xml_path, 'r', encoding='utf-8') as f:
            raw_xml = f.read()
    else:
        raise ValueError('xml_path or xml_content required')

    analysis = {
        'file': extracted['file'],
        'pous': [],
        'summary': {
            'total_variables': 0,
            'mappable_outputs': [],
            'mappable_inputs': [],
            'non_mappable': [],
            'required_physical_devices': set(),
        }
    }

    for pou in extracted['pous']:
        pou_analysis = {
            'name': pou['name'],
            'type': pou['type'],
            'classified_variables': [],
        }

        direction_map = {
            'inputs': 'input',
            'outputs': 'output',
            'inouts': 'inout',
            'locals': 'local',
        }

        for section, direction in direction_map.items():
            for var in pou['variables'][section]:
                classified = classify_variable(var, direction, pou_name=pou['name'])
                pou_analysis['classified_variables'].append(classified)
                analysis['summary']['total_variables'] += 1

                if classified['mappable'] and direction == 'output':
                    analysis['summary']['mappable_outputs'].append(classified)
                    for kw in classified['keywords']['actuator_keywords']:
                        analysis['summary']['required_physical_devices'].add(kw['desc'])
                elif classified['mappable'] and direction == 'input':
                    analysis['summary']['mappable_inputs'].append(classified)
                else:
                    analysis['summary']['non_mappable'].append(classified)

        analysis['pous'].append(pou_analysis)

    # set → list for serialization
    analysis['summary']['required_physical_devices'] = sorted(list(analysis['summary']['required_physical_devices']))

    # 프론트엔드용 카운트 추가 (리스트도 보존)
    analysis['summary']['mappable_outputs_count'] = len(analysis['summary']['mappable_outputs'])
    analysis['summary']['mappable_inputs_count'] = len(analysis['summary']['mappable_inputs'])
    analysis['summary']['non_mappable_count'] = len(analysis['summary']['non_mappable'])

    for pou_a in analysis['pous']:
        cvars = pou_a['classified_variables']
        pou_a['pou_name'] = pou_a.pop('name')
        pou_a['pou_type'] = pou_a.pop('type')
        pou_a['mappable_outputs'] = [v for v in cvars if v['mappable'] and v['direction'] == 'output']
        pou_a['mappable_inputs'] = [v for v in cvars if v['mappable'] and v['direction'] == 'input']
        pou_a['variables'] = {
            'output': [v for v in cvars if v['direction'] == 'output'],
            'input': [v for v in cvars if v['direction'] == 'input'],
            'local': [v for v in cvars if v['direction'] in ('local', 'inout')],
        }

    # ═══ 코드 본문 분석: 변수 관계 그래프 추출 ═══
    try:
        from plc_code_analyzer import analyze_plcopen_code_body
        # POU별 입출력 변수 목록 구축
        pou_vars = {}
        for pou_a in analysis['pous']:
            pou_name = pou_a['pou_name']
            pou_vars[pou_name] = {
                'inputs': [v['name'] for v in pou_a.get('mappable_inputs', [])],
                'outputs': [v['name'] for v in pou_a.get('mappable_outputs', [])],
            }
            # 전체 입력/출력도 포함 (매핑 불가 변수도 관계 분석에 필요)
            for v in pou_a.get('variables', {}).get('input', []):
                if v['name'] not in pou_vars[pou_name]['inputs']:
                    pou_vars[pou_name]['inputs'].append(v['name'])
            for v in pou_a.get('variables', {}).get('output', []):
                if v['name'] not in pou_vars[pou_name]['outputs']:
                    pou_vars[pou_name]['outputs'].append(v['name'])

        code_analysis = analyze_plcopen_code_body(raw_xml, pou_vars)

        # 결과를 각 POU에 첨부
        for pou_a in analysis['pous']:
            pou_name = pou_a['pou_name']
            if pou_name in code_analysis:
                pou_a['code_relationships'] = code_analysis[pou_name]
    except Exception:
        pass  # 코드 분석 실패 시 기존 동작 유지

    return analysis


def print_analysis_report(analysis):
    """분석 결과 출력"""
    print("=" * 70)
    print(f"  PLCopen XML 변수 분석 리포트: {analysis['file']}")
    print("=" * 70)

    for pou in analysis['pous']:
        pou_name = pou.get('pou_name', pou.get('name', ''))
        pou_type = pou.get('pou_type', pou.get('type', ''))
        print(f"\n  POU: {pou_name} ({pou_type})")
        print("-" * 70)

        # classified_variables 또는 variables dict에서 가져오기
        if 'classified_variables' in pou:
            all_vars = pou['classified_variables']
        else:
            all_vars = []
            for d in ('output', 'input', 'local'):
                all_vars.extend(pou.get('variables', {}).get(d, []))

        outputs = [v for v in all_vars if v['direction'] == 'output']
        inputs = [v for v in all_vars if v['direction'] == 'input']
        locals_ = [v for v in all_vars if v['direction'] in ('local', 'inout')]

        if outputs:
            print(f"\n  [OUTPUT 변수] ({len(outputs)}개)")
            print(f"  {'변수명':<20} {'타입':<10} {'분류':<18} {'매핑가능':<6} {'키워드':<20} {'추천 조인트'}")
            print(f"  {'─'*20} {'─'*10} {'─'*18} {'─'*6} {'─'*20} {'─'*12}")
            for v in outputs:
                kws = ', '.join([k['keyword'] for k in v['keywords']['actuator_keywords']])
                mappable = '✅' if v['mappable'] else '—'
                joint = v['recommended_joint_type'] or '—'
                print(f"  {v['name']:<20} {v['type']:<10} {v['category']:<18} {mappable:<6} {kws or '—':<20} {joint}")

        if inputs:
            print(f"\n  [INPUT 변수] ({len(inputs)}개)")
            print(f"  {'변수명':<20} {'타입':<10} {'분류':<18} {'매핑가능':<6} {'키워드'}")
            print(f"  {'─'*20} {'─'*10} {'─'*18} {'─'*6} {'─'*20}")
            for v in inputs:
                kws_s = ', '.join([k['keyword'] for k in v['keywords']['sensor_keywords']])
                kws_c = ', '.join([k['keyword'] for k in v['keywords']['control_keywords']])
                kws = kws_s or kws_c or '—'
                mappable = '✅' if v['mappable'] else '—'
                print(f"  {v['name']:<20} {v['type']:<10} {v['category']:<18} {mappable:<6} {kws}")

        if locals_:
            print(f"\n  [LOCAL/INOUT 변수] ({len(locals_)}개)")
            for v in locals_:
                print(f"  {v['name']:<20} {v['type']:<10} (내부 변수 — 매핑 대상 아님)")

    # 요약
    summary = analysis['summary']
    mo = summary['mappable_outputs']
    mi = summary['mappable_inputs']
    nm = summary['non_mappable']
    mo_count = len(mo) if isinstance(mo, list) else mo
    mi_count = len(mi) if isinstance(mi, list) else mi
    nm_count = len(nm) if isinstance(nm, list) else nm

    print(f"\n{'=' * 70}")
    print(f"  분석 요약")
    print(f"{'=' * 70}")
    print(f"  총 변수 수:          {summary['total_variables']}")
    print(f"  매핑 가능 출력:      {mo_count}개")
    print(f"  매핑 가능 입력:      {mi_count}개")
    print(f"  매핑 불필요:         {nm_count}개")

    if isinstance(mo, list) and mo:
        print(f"\n  ── 매핑 가능 출력 (URDF 조인트 연결 후보) ──")
        for v in mo:
            motion = ', '.join(v['motion_types']) if v['motion_types'] else '미정'
            joint = v['recommended_joint_type'] or '미정'
            print(f"    → {v['name']:<20} [{v['type']}] 운동: {motion}, 추천 조인트: {joint}")

    if isinstance(mi, list) and mi:
        print(f"\n  ── 매핑 가능 입력 (URDF 센서/피드백 후보) ──")
        for v in mi:
            sensor_info = ', '.join([k['type'] for k in v['keywords']['sensor_keywords']]) or '일반'
            print(f"    → {v['name']:<20} [{v['type']}] 센서 타입: {sensor_info}")

    if summary['required_physical_devices']:
        print(f"\n  ── 필요 물리 장치 (URDF에 있어야 할 부품) ──")
        for dev in sorted(summary['required_physical_devices']):
            print(f"    • {dev}")

    print(f"\n{'=' * 70}")


# === CLI 실행 ===
if __name__ == '__main__':
    import sys

    if len(sys.argv) < 2:
        # 기본: codesys_test 폴더의 모든 XML
        test_dir = Path(__file__).parent.parent / 'codesys_test'
        xml_files = sorted(test_dir.glob('*_transpiled.xml'))
    else:
        xml_files = [Path(sys.argv[1])]

    for xml_file in xml_files:
        analysis = analyze_plcopen_for_mapping(xml_file)
        print_analysis_report(analysis)
        print("\n")
