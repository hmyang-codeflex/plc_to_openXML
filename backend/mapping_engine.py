"""
Mapping Engine — PLC 변수 ↔ URDF 조인트 자동 매핑
Phase 2 Step 2: 3-Tier 매칭 (Tier A: DOC 직접, Tier B: 시맨틱 속성, Tier C: 추론)

v2.0 — 강화된 시맨틱 엔진:
  - 계층적 URDF 분석 (parent-child 체인)
  - 쌍 조인트 감지 (gripper L/R, pusher L/R)
  - 컨베이어 링크 기반 매칭
  - 운동학적 체인 위치 점수
  - 센서-조인트 근접 기반 추론
"""

import re
import math
from typing import Dict, List, Optional, Tuple, Set
from difflib import SequenceMatcher


# ── PLC 키워드 → URDF 기능 그룹 매핑 (확장) ──
PLC_TO_URDF_FUNCTIONAL_MAP = {
    # 로봇 암 관련
    'motor': ['robot_arm', 'conveyor'],
    'axis': ['robot_arm'],
    'joint': ['robot_arm'],
    'arm': ['robot_arm'],
    'shoulder': ['robot_arm'],
    'elbow': ['robot_arm'],
    'wrist': ['robot_arm', 'gripper'],
    'rotate': ['robot_arm', 'gripper'],
    'rotation': ['robot_arm', 'gripper'],
    'lift': ['robot_arm'],
    'lower': ['robot_arm'],
    'height': ['robot_arm'],
    'z': ['robot_arm'],
    'quill': ['robot_arm'],
    'scara': ['robot_arm'],
    'robot': ['robot_arm'],
    'j1': ['robot_arm'], 'j2': ['robot_arm'], 'j3': ['robot_arm'], 'j4': ['robot_arm'],
    # 그리퍼 관련
    'gripper': ['gripper'],
    'grip': ['gripper'],
    'finger': ['gripper'],
    'clamp': ['gripper'],
    'jaw': ['gripper'],
    'pick': ['gripper'],
    'place': ['gripper'],
    'vacuum': ['gripper'],
    'suction': ['gripper'],
    # open/close는 컨텍스트 의존적 — 단독으로 기능 그룹 결정하지 않음
    # 'open'/'close'를 gripper에만 넣으면 stopper_open도 gripper로 오매핑됨
    # 컨베이어 관련 (slide와 구분)
    'conveyor': ['conveyor'],
    'belt': ['conveyor'],
    'transport': ['conveyor'],
    'feed': ['conveyor'],
    'roller': ['conveyor'],
    # 푸셔 관련
    'pusher': ['pusher'],
    'push': ['pusher'],
    'cylinder': ['pusher'],
    'piston': ['pusher'],
    'extend': ['pusher'],
    'retract': ['pusher'],
    # 슬라이더 관련 (컨베이어/그리퍼 아닌 순수 슬라이드)
    'slide': ['slide', 'pusher'],
    'slider': ['slide'],
    'linear': ['slide'],
    'stroke': ['slide', 'pusher'],
    # 팔렛·스토퍼 (스토퍼는 pallet 조인트를 제어하는 경우가 많음)
    'pallet': ['pallet', 'stopper'],
    'stop': ['stopper', 'pallet'],
    'stopper': ['stopper', 'pallet'],
    'block': ['stopper', 'pallet'],
    'sol': ['stopper', 'pallet'],  # 솔레노이드 = 공압 스토퍼
    # 램프·인디케이터 (매핑 불가 — 물리 조인트 아님)
    'lamp': [],
    'light': [],
    'led': [],
    'indicator': [],
    'buzzer': [],
    'alarm': [],
}

# ── PLC 키워드 → URDF 조인트 타입 호환성 ──
KEYWORD_JOINT_TYPE_AFFINITY = {
    'rotate': 'revolute', 'rotation': 'revolute', 'angle': 'revolute',
    'theta': 'revolute', 'deg': 'revolute', 'turn': 'revolute', 'swing': 'revolute',
    'slide': 'prismatic', 'slider': 'prismatic', 'extend': 'prismatic',
    'retract': 'prismatic', 'push': 'prismatic', 'lift': 'prismatic',
    'lower': 'prismatic', 'height': 'prismatic', 'stroke': 'prismatic',
    'linear': 'prismatic', 'grip': 'prismatic', 'finger': 'prismatic',
    'position': None, 'speed': None, 'velocity': None, 'run': None,
}

# ── 센서 키워드 ──
SENSOR_KEYWORDS = {
    'proximity': 'sensor', 'detect': 'sensor', 'sensor': 'sensor',
    'limit': 'sensor', 'switch': 'sensor', 'photo': 'sensor',
    'encoder': 'sensor', 'home': 'sensor', 'inp': 'sensor',
}

# ── 쌍 조인트 감지용 패턴 ──
PAIRED_JOINT_PATTERNS = [
    # (regex_pattern, group_name, description)
    (r'(?i)(finger|grip|jaw|clamp)', 'gripper_pair', '그리퍼 핑거'),
    (r'(?i)(push|pusher|cylinder)', 'pusher_pair', '푸셔'),
]

# ── 비물리적 변수 (매핑에서 제외하면 좋을 키워드) ──
NON_PHYSICAL_OUTPUT_KEYWORDS = {'lamp', 'light', 'led', 'indicator', 'buzzer', 'alarm', 'display', 'hmi'}


def _tokenize(name: str) -> List[str]:
    """변수/조인트 이름을 의미 토큰으로 분리"""
    tokens = re.sub(r'([a-z])([A-Z])', r'\1_\2', name)
    tokens = re.sub(r'([a-zA-Z])(\d)', r'\1_\2', tokens)
    tokens = re.sub(r'(\d)([a-zA-Z])', r'\1_\2', tokens)
    parts = [t.lower().strip() for t in re.split(r'[_\-\s]+', tokens) if t.strip()]
    return [p for p in parts if len(p) > 0]


# 의미 없는 단일 문자 토큰 (L/R = Left/Right 등 컨텍스트에 따라 다른 의미)
_TRIVIAL_TOKENS = {'b', 'i', 'r', 'l', 'w', 'q', 'v', 'x', 'y', 'z', 'e', 'a', 'o', 'u', 's', 'n', 'm'}


def _keyword_similarity(plc_tokens: List[str], urdf_tokens: List[str]) -> float:
    """PLC 토큰과 URDF 토큰 간 키워드 유사도 계산 (0~1)
    
    단일 문자 토큰은 제외하여 'l'↔'l' 같은 우연 매칭 방지.
    """
    if not plc_tokens or not urdf_tokens:
        return 0.0

    # 의미 있는 토큰만 필터링 (길이 2 이상)
    plc_meaningful = [t for t in plc_tokens if len(t) > 1 and t not in _TRIVIAL_TOKENS]
    urdf_meaningful = [t for t in urdf_tokens if len(t) > 1 and t not in _TRIVIAL_TOKENS]

    if not plc_meaningful:
        return 0.0

    matches = 0
    total = len(plc_meaningful)

    for pt in plc_meaningful:
        best_match = 0.0
        for ut in urdf_meaningful:
            if pt == ut:
                best_match = max(best_match, 1.0)
            elif len(pt) > 2 and len(ut) > 2:
                if pt in ut or ut in pt:
                    best_match = max(best_match, 0.7)
                elif SequenceMatcher(None, pt, ut).ratio() > 0.75:
                    best_match = max(best_match, 0.5)
        matches += best_match

    return min(matches / total, 1.0) if total > 0 else 0.0


def _type_compatibility_score(plc_var: Dict, urdf_joint: Dict) -> float:
    """PLC 변수 데이터 타입 ↔ URDF 조인트 타입 호환성 점수"""
    plc_type = plc_var.get('type', '').upper()
    j_type = urdf_joint.get('type', '')

    if plc_type == 'BOOL':
        if j_type == 'prismatic':
            limits = urdf_joint.get('limits', {})
            if limits:
                stroke = abs(limits.get('upper', 0) - limits.get('lower', 0))
                if stroke < 0.2:
                    return 0.85
            return 0.5
        return 0.2

    if plc_type in ('REAL', 'LREAL'):
        if j_type in ('revolute', 'continuous'):
            return 0.9
        if j_type == 'prismatic':
            return 0.7
        return 0.3

    if plc_type in ('INT', 'DINT', 'WORD'):
        return 0.5

    return 0.4


# ── open/close 컨텍스트 분석용 ──
_STOPPER_CONTEXT_KEYWORDS = {'stopper', 'stop', 'sol', 'pallet', 'block', 'gate', 'valve'}
_GRIPPER_CONTEXT_KEYWORDS = {'gripper', 'grip', 'finger', 'jaw', 'clamp', 'pick', 'vacuum'}


def _resolve_open_close_group(all_plc_keywords: List[str]) -> Optional[str]:
    """open/close 키워드의 기능 그룹을 주변 키워드 컨텍스트로 결정"""
    kw_set = set(all_plc_keywords)
    if kw_set & _STOPPER_CONTEXT_KEYWORDS:
        return 'pallet'  # stopper_open → pallet
    if kw_set & _GRIPPER_CONTEXT_KEYWORDS:
        return 'gripper'  # gripper_open → gripper
    return None  # 판단 불가


def _functional_group_score(plc_keywords: List[str], urdf_func_group: Optional[str],
                            urdf_joint: Optional[Dict] = None) -> float:
    """PLC 키워드에서 추론한 기능 그룹 ↔ URDF 기능 그룹 매칭 점수 (강화)"""
    if not urdf_func_group:
        return 0.1

    best_score = 0.1

    # open/close 컨텍스트 해석
    has_open_close = bool({'open', 'close'} & set(plc_keywords))
    resolved_oc_group = None
    if has_open_close:
        resolved_oc_group = _resolve_open_close_group(plc_keywords)

    for kw in plc_keywords:
        # open/close는 컨텍스트 기반 처리
        if kw in ('open', 'close'):
            if resolved_oc_group and resolved_oc_group == urdf_func_group:
                best_score = max(best_score, 0.9)
            elif resolved_oc_group and resolved_oc_group != urdf_func_group:
                best_score = max(best_score, 0.1)  # 불일치 시 낮은 점수
            continue

        mapped_groups = PLC_TO_URDF_FUNCTIONAL_MAP.get(kw, [])

        # 정확 일치
        if urdf_func_group in mapped_groups:
            best_score = max(best_score, 0.9)
            continue

        # 관련 그룹 (slide ↔ pusher 등)
        related_groups = {
            'slide': {'pusher', 'pallet', 'stopper'},
            'pusher': {'slide'},
            'gripper': {'slide'},
            'pallet': {'stopper', 'slide'},
            'stopper': {'pallet', 'slide'},
            'conveyor': set(),
            'robot_arm': set(),
        }

        # 매핑 그룹 간 관련성
        for mg in mapped_groups:
            if mg == urdf_func_group:
                best_score = max(best_score, 0.9)
            elif mg in related_groups.get(urdf_func_group, set()):
                best_score = max(best_score, 0.7)
            elif urdf_func_group in related_groups.get(mg, set()):
                best_score = max(best_score, 0.7)

    return best_score


def _extract_numeric_index(name: str) -> Optional[int]:
    """이름에서 숫자 인덱스 추출 (예: Axis_1 → 1, J2 → 2)"""
    m = re.search(r'(\d+)', name)
    if m:
        return int(m.group(1))
    return None


def _is_non_physical_var(var: Dict) -> bool:
    """비물리적 변수(인디케이터/HMI)인지 판단"""
    category = var.get('category', '')
    if category in ('INDICATOR', 'HMI_OUTPUT'):
        return True
    tokens = _tokenize(var.get('name', ''))
    return bool(set(tokens) & NON_PHYSICAL_OUTPUT_KEYWORDS)


def _detect_paired_joints(urdf_joints: List[Dict]) -> Dict[str, List[Dict]]:
    """쌍 조인트 감지 (예: Slider_41/42→그리퍼 좌/우)
    
    같은 parent_link를 공유하고 같은 type+axis를 가진 조인트 쌍을 찾음.
    이름 기반 대신 parent_link 기반으로 그룹핑 (Slider_XX 같은 패턴에서도 동작).
    """
    pairs = {}

    # parent_link 기반 그룹핑
    parent_groups = {}
    for j in urdf_joints:
        parent = j.get('parent_link', '')
        if not parent:
            continue
        if parent not in parent_groups:
            parent_groups[parent] = []
        parent_groups[parent].append(j)

    for parent, joints in parent_groups.items():
        if len(joints) != 2:
            continue

        j1, j2 = joints
        # 같은 타입, 같은 주축이면 쌍
        if (j1['type'] == j2['type'] and
            j1.get('primary_axis') == j2.get('primary_axis')):

            # 기능 그룹으로 쌍 종류 판별
            fg1 = j1.get('functional_group') or ''
            fg2 = j2.get('functional_group') or ''
            fg = fg1 or fg2 or ''

            if 'gripper' in fg:
                pair_label = 'gripper_pair'
            elif 'pusher' in fg:
                pair_label = 'pusher_pair'
            else:
                pair_label = f'{fg}_pair' if fg else 'symmetric_pair'

            pairs[pair_label] = joints

    return pairs


def _build_joint_context(urdf_joints: List[Dict], urdf_chains: List[Dict],
                         urdf_conveyors: List[Dict]) -> Dict:
    """각 URDF 조인트에 대해 확장된 컨텍스트 정보 구축"""
    context = {}

    # 조인트 이름 → 조인트 맵
    joint_map = {j['name']: j for j in urdf_joints}

    # 체인 위치 인덱스
    chain_positions = {}
    for chain in urdf_chains:
        for idx, jname in enumerate(chain['joints']):
            chain_positions[jname] = {
                'chain_idx': idx,
                'chain_length': chain['length'],
                'chain_position_ratio': idx / (chain['length'] - 1) if chain['length'] > 1 else 0,
                'chain_groups': chain.get('functional_groups', []),
            }

    # 쌍 조인트 감지
    paired = _detect_paired_joints(urdf_joints)
    paired_map = {}
    for label, pair_joints in paired.items():
        for j in pair_joints:
            partner = [pj for pj in pair_joints if pj['name'] != j['name']]
            paired_map[j['name']] = {
                'pair_label': label,
                'partner': partner[0]['name'] if partner else None,
            }

    # 컨베이어 연관 조인트 감지 (컨베이어 링크와 같은 parent를 공유)
    conveyor_links = {c['link_name'] for c in urdf_conveyors}
    conveyor_parents = {c.get('parent_link') for c in urdf_conveyors if c.get('parent_link')}

    for j in urdf_joints:
        jname = j['name']
        ctx = {
            'chain': chain_positions.get(jname),
            'paired': paired_map.get(jname),
            'near_conveyor': (j.get('parent_link') in conveyor_parents or
                             j.get('child_link') in conveyor_links),
        }

        # parent 링크의 기능 그룹 추론
        parent_keywords = _tokenize(j.get('parent_link', ''))
        child_keywords = _tokenize(j.get('child_link', ''))
        ctx['parent_func_keywords'] = parent_keywords
        ctx['child_func_keywords'] = child_keywords

        context[jname] = ctx

    return context


def _value_map_suggestion(plc_var: Dict, urdf_joint: Dict) -> Optional[Dict]:
    """PLC 변수 값 ↔ URDF 조인트 값 변환 맵 제안"""
    plc_type = plc_var.get('type', '').upper()
    j_type = urdf_joint.get('type', '')
    limits = urdf_joint.get('limits', {})

    if plc_type == 'BOOL' and j_type == 'prismatic' and limits:
        lower = limits.get('lower', 0)
        upper = limits.get('upper', 0)
        return {
            'type': 'bool_to_position',
            'false_value': lower,
            'true_value': upper,
            'unit': 'm',
            'description': f'BOOL FALSE→{lower}m, TRUE→{upper}m'
        }

    if plc_type in ('REAL', 'LREAL') and limits:
        if j_type in ('revolute', 'continuous'):
            return {
                'type': 'direct_rad',
                'min': limits.get('lower', 0),
                'max': limits.get('upper', 0),
                'unit': 'rad',
                'description': f'REAL 값을 라디안으로 직접 매핑'
            }
        elif j_type == 'prismatic':
            return {
                'type': 'direct_m',
                'min': limits.get('lower', 0),
                'max': limits.get('upper', 0),
                'unit': 'm',
                'description': f'REAL 값을 미터로 직접 매핑'
            }
    
    if plc_type == 'BOOL' and j_type in ('revolute', 'continuous') and limits:
        lower = limits.get('lower', 0)
        upper = limits.get('upper', 0)
        return {
            'type': 'bool_to_angle',
            'false_value': lower,
            'true_value': upper,
            'unit': 'rad',
            'description': f'BOOL FALSE→{lower:.3f}rad, TRUE→{upper:.3f}rad'
        }

    return None


def generate_mapping(plc_analysis: Dict, urdf_analysis: Dict, *, skip_doc: bool = False) -> Dict:
    """
    PLC 변수 분석 결과와 URDF 파싱 결과를 받아 자동 매핑 생성.
    v2.0 — 강화된 시맨틱 엔진.
    skip_doc=True이면 Tier A(DOC 직접 참조) 건너뜀.
    """
    urdf_joints = urdf_analysis.get('movable_joints', [])
    urdf_sensors = urdf_analysis.get('sensors', [])
    urdf_conveyors = urdf_analysis.get('conveyors', [])
    urdf_chains = urdf_analysis.get('kinematic_chains', [])

    # URDF 조인트 컨텍스트 구축 (체인 위치, 쌍, 컨베이어 연관)
    joint_context = _build_joint_context(urdf_joints, urdf_chains, urdf_conveyors)

    # PLC 코드 본문에서 추출한 변수 관계 그래프 수집
    code_relationships = {}
    for pou in plc_analysis.get('pous', []):
        pou_name = pou.get('pou_name', '')
        cr = pou.get('code_relationships')
        if cr:
            code_relationships[pou_name] = cr

    # 변수별 코드 구조 특성 추출 (키워드가 아닌 코드 동작 기반)
    var_code_info = _build_var_code_info(code_relationships)

    # PLC 변수 수집 (모든 POU에서)
    plc_outputs = []
    plc_inputs = []

    for pou in plc_analysis.get('pous', []):
        pou_name = pou.get('pou_name', '')
        pou_type = pou.get('pou_type', '')

        for var in pou.get('mappable_outputs', []):
            var['_pou_name'] = pou_name
            var['_pou_type'] = pou_type
            plc_outputs.append(var)

        for var in pou.get('mappable_inputs', []):
            var['_pou_name'] = pou_name
            var['_pou_type'] = pou_type
            plc_inputs.append(var)

    # 비물리적 변수 분리 (매핑 시도하지 않음)
    physical_outputs = [v for v in plc_outputs if not _is_non_physical_var(v)]
    non_physical = [v for v in plc_outputs if _is_non_physical_var(v)]

    mappings = []
    mapped_urdf_joints = set()
    mapped_urdf_sensors = set()
    mapped_plc_vars = set()

    # ═══ Tier A: DOC/주석 직접 참조 매칭 ═══
    tier_a_mappings = [] if skip_doc else _tier_a_doc_matching(physical_outputs + plc_inputs, urdf_joints, urdf_sensors)
    for m in tier_a_mappings:
        m['tier'] = 'A'
        m['tier_name'] = 'DOC 직접 참조'
        mappings.append(m)
        mapped_plc_vars.add(m['plc_var_key'])
        if m.get('urdf_joint'):
            mapped_urdf_joints.add(m['urdf_joint'])
        if m.get('urdf_sensor'):
            mapped_urdf_sensors.add(m['urdf_sensor'])

    # ═══ 컨베이어 링크 매핑 (Tier B보다 먼저 — 컨베이어 변수가 잘못된 조인트에 매핑되지 않도록) ═══
    remaining_outputs_for_conv = [v for v in physical_outputs if _var_key(v) not in mapped_plc_vars]
    conveyor_mappings = _match_conveyor_links(remaining_outputs_for_conv, urdf_conveyors, mapped_plc_vars)
    for cm in conveyor_mappings:
        cm['tier'] = 'B'
        cm['tier_name'] = '컨베이어 링크 매칭'
        mappings.append(cm)
        mapped_plc_vars.add(cm['plc_var_key'])

    # ═══ Tier B: 강화된 시맨틱 속성 매칭 ═══
    remaining_outputs = [v for v in physical_outputs if _var_key(v) not in mapped_plc_vars]
    remaining_inputs = [v for v in plc_inputs if _var_key(v) not in mapped_plc_vars]
    remaining_joints = [j for j in urdf_joints if j['name'] not in mapped_urdf_joints]
    remaining_sensors = [s for s in urdf_sensors if s['link_name'] not in mapped_urdf_sensors]

    tier_b_mappings = _tier_b_semantic_matching(
        remaining_outputs, remaining_inputs,
        remaining_joints, remaining_sensors, urdf_conveyors, urdf_chains, joint_context,
        var_code_info,
    )
    for m in tier_b_mappings:
        m['tier'] = 'B'
        m['tier_name'] = '시맨틱 속성 매칭'
        mappings.append(m)
        mapped_plc_vars.add(m['plc_var_key'])
        if m.get('urdf_joint'):
            mapped_urdf_joints.add(m['urdf_joint'])
        if m.get('urdf_sensor'):
            mapped_urdf_sensors.add(m['urdf_sensor'])

    # ═══ Tier C: 강화된 추론 매칭 ═══
    remaining_outputs = [v for v in physical_outputs if _var_key(v) not in mapped_plc_vars]
    remaining_inputs = [v for v in plc_inputs if _var_key(v) not in mapped_plc_vars]
    remaining_joints = [j for j in urdf_joints if j['name'] not in mapped_urdf_joints]
    remaining_sensors = [s for s in urdf_sensors if s['link_name'] not in mapped_urdf_sensors]

    tier_c_mappings = _tier_c_inference_matching(
        remaining_outputs, remaining_inputs,
        remaining_joints, remaining_sensors, joint_context, urdf_conveyors
    )
    for m in tier_c_mappings:
        m['tier'] = 'C'
        m['tier_name'] = '추론 매칭'
        mappings.append(m)
        mapped_plc_vars.add(m['plc_var_key'])
        if m.get('urdf_joint'):
            mapped_urdf_joints.add(m['urdf_joint'])
        if m.get('urdf_sensor'):
            mapped_urdf_sensors.add(m['urdf_sensor'])

    # ═══ 코드 구조 기반 관련 변수 매핑 (접두사 그룹핑 대체) ═══
    # 코드 분석 결과가 있으면: output_feedback + variable_groups 사용
    # 없으면: 기존 접두사 기반 그룹핑으로 폴백
    if code_relationships:
        _apply_code_relationship_mappings(
            code_relationships, mappings, mapped_plc_vars, mapped_urdf_joints,
            physical_outputs, plc_inputs,
        )
    else:
        # 코드 분석 결과 없을 때만 접두사 그룹핑 폴백
        _apply_prefix_grouping_fallback(
            mappings, mapped_plc_vars, physical_outputs, plc_inputs,
        )

    # ═══ 미매핑 항목 ═══
    unmapped_plc = [
        {'name': v['name'], 'category': v.get('category', ''), 'pou': v.get('_pou_name', ''),
         'type': v.get('type', ''), 'direction': 'output'}
        for v in physical_outputs
        if _var_key(v) not in mapped_plc_vars
    ]
    unmapped_plc += [
        {'name': v['name'], 'category': v.get('category', ''), 'pou': v.get('_pou_name', ''),
         'type': v.get('type', ''), 'direction': 'input'}
        for v in plc_inputs
        if _var_key(v) not in mapped_plc_vars
    ]
    # 비물리적 변수도 추가 (별도 표시)
    unmapped_plc += [
        {'name': v['name'], 'category': v.get('category', ''), 'pou': v.get('_pou_name', ''),
         'type': v.get('type', ''), 'direction': 'output', 'non_physical': True}
        for v in non_physical
    ]

    unmapped_urdf = [
        {'name': j['name'], 'type': j['type'], 'functional_group': j.get('functional_group', '')}
        for j in urdf_joints
        if j['name'] not in mapped_urdf_joints
    ]
    unmapped_urdf += [
        {'name': s['link_name'], 'type': 'sensor'}
        for s in urdf_sensors
        if s['link_name'] not in mapped_urdf_sensors
    ]

    # ═══ 요약 ═══
    physical_unmapped = [u for u in unmapped_plc if not u.get('non_physical')]
    summary = {
        'total_mappings': len(mappings),
        'tier_a_count': sum(1 for m in mappings if m['tier'] == 'A'),
        'tier_b_count': sum(1 for m in mappings if m['tier'] == 'B'),
        'tier_c_count': sum(1 for m in mappings if m['tier'] == 'C'),
        'high_confidence': sum(1 for m in mappings if m.get('confidence', 0) >= 0.7),
        'medium_confidence': sum(1 for m in mappings if 0.4 <= m.get('confidence', 0) < 0.7),
        'low_confidence': sum(1 for m in mappings if m.get('confidence', 0) < 0.4),
        'unmapped_plc_count': len(physical_unmapped),
        'unmapped_urdf_count': len(unmapped_urdf),
        'non_physical_count': len(non_physical),
        'plc_total_mappable': len(physical_outputs) + len(plc_inputs),
        'urdf_total_targets': len(urdf_joints) + len(urdf_sensors),
        'paired_joints': {k: [j['name'] for j in v] for k, v in _detect_paired_joints(urdf_joints).items()},
    }

    return {
        'mappings': mappings,
        'unmapped_plc': unmapped_plc,
        'unmapped_urdf': unmapped_urdf,
        'summary': summary,
    }


def _match_conveyor_links(plc_vars: List[Dict], urdf_conveyors: List[Dict],
                          already_mapped: Set[str]) -> List[Dict]:
    """컨베이어 키워드가 있는 PLC 변수를 URDF 컨베이어 링크에 매핑"""
    results = []
    used_conveyors = set()

    for var in plc_vars:
        if _var_key(var) in already_mapped:
            continue

        tokens = _tokenize(var.get('name', ''))
        kw_data = var.get('keywords', {})
        all_kws = tokens[:]
        if isinstance(kw_data, dict):
            for kw_list in kw_data.values():
                if isinstance(kw_list, list):
                    for k in kw_list:
                        if isinstance(k, dict):
                            all_kws.append(k.get('keyword', ''))
                        elif isinstance(k, str):
                            all_kws.append(k)

        conveyor_kws = {'conveyor', 'belt', 'transport', 'feed', 'roller'}
        if not (set(all_kws) & conveyor_kws):
            continue

        # 가장 적합한 컨베이어 찾기
        for conv in urdf_conveyors:
            if conv['link_name'] in used_conveyors:
                continue

            results.append({
                'plc_var_key': _var_key(var),
                'plc_var_name': var['name'],
                'plc_var_type': var.get('type', ''),
                'plc_category': var.get('category', ''),
                'plc_pou': var.get('_pou_name', ''),
                'urdf_joint': conv['link_name'],  # 링크지만 joint 필드에 저장
                'urdf_joint_type': 'conveyor_link',
                'urdf_functional_group': 'conveyor',
                'confidence': 0.75,
                'reason': f'컨베이어 키워드 매칭: {", ".join(set(all_kws) & conveyor_kws)} → {conv["link_name"]}',
                'value_map': {
                    'type': 'speed_control',
                    'description': 'PLC 값 → 컨베이어 속도/활성화 제어',
                    'unit': 'bool' if var.get('type', '').upper() == 'BOOL' else 'speed',
                },
            })
            used_conveyors.add(conv['link_name'])
            already_mapped.add(_var_key(var))
            break

    return results


# ── 스토퍼 관련 PLC 키워드 ──
_STOPPER_PLC_KEYWORDS = {'stopper', 'stop', 'sol', 'pallet', 'block', 'gate', 'valve'}


def _match_stopper_to_pallet(plc_vars: List[Dict], urdf_joints: List[Dict],
                             joint_context: Dict) -> List[Dict]:
    """스토퍼/팔렛 변수를 URDF 팔렛/스토퍼 조인트에 전용 매칭.
    
    스토퍼 변수 식별 기준:
    - 이름에 stopper/stop/sol/pallet/block 키워드 포함
    - ACTUATOR 카테고리
    
    URDF 조인트 필터:
    - functional_group이 pallet/stopper/slide 중 하나
    - gripper 쌍은 명시적 제외
    - 스트로크 크기로 우선순위 (큰 스트로크 = 스토퍼)
    """
    results = []

    # 스토퍼 관련 PLC 출력 변수 식별
    stopper_vars = []
    for var in plc_vars:
        tokens = set(_tokenize(var.get('name', '')))
        plc_kws = set(_extract_plc_keywords(var))
        all_kws = tokens | plc_kws
        if all_kws & _STOPPER_PLC_KEYWORDS:
            stopper_vars.append(var)

    if not stopper_vars:
        return results

    # 팔렛/스토퍼 관련 URDF 조인트 필터 (그리퍼 쌍 제외)
    pallet_joints = []
    for j in urdf_joints:
        fg = j.get('functional_group', '') or ''
        # 그리퍼 쌍은 제외
        ctx = joint_context.get(j['name'], {})
        if ctx.get('paired') and 'gripper' in ctx['paired'].get('pair_label', ''):
            continue
        # pallet/stopper 기능 그룹, 또는 slide(일반 슬라이더) 중 큰 스트로크
        if fg in ('pallet', 'stopper'):
            pallet_joints.append(j)
        elif fg == 'slide' and j['type'] == 'prismatic':
            limits = j.get('limits', {})
            if limits:
                stroke = abs(limits.get('upper', 0) - limits.get('lower', 0)) * 1000
                if stroke >= 50:  # 50mm 이상이면 스토퍼 후보
                    pallet_joints.append(j)

    if not pallet_joints:
        return results

    # 스트로크 크기 기준 정렬 (큰 스트로크 우선)
    def _get_stroke(j):
        limits = j.get('limits', {})
        if limits:
            return abs(limits.get('upper', 0) - limits.get('lower', 0))
        return 0
    pallet_joints.sort(key=_get_stroke, reverse=True)

    used_joints = set()
    for var in stopper_vars:
        if not pallet_joints:
            break

        # 가장 적합한 팔렛 조인트 찾기
        best_joint = None
        best_score = 0
        for j in pallet_joints:
            if j['name'] in used_joints:
                continue
            score = 0.7  # 기본 점수 (기능 그룹 일치)
            fg = j.get('functional_group', '')
            if fg in ('pallet', 'stopper'):
                score += 0.15  # pallet/stopper 직접 매칭 보너스
            stroke_m = _get_stroke(j)
            if stroke_m >= 0.1:
                score += 0.05
            if score > best_score:
                best_score = score
                best_joint = j

        if best_joint:
            value_map = _value_map_suggestion(var, best_joint)
            fg = best_joint.get('functional_group', '')
            stroke_mm = _get_stroke(best_joint) * 1000
            results.append({
                'plc_var_key': _var_key(var),
                'plc_var_name': var['name'],
                'plc_var_type': var.get('type', ''),
                'plc_category': var.get('category', ''),
                'plc_pou': var.get('_pou_name', ''),
                'urdf_joint': best_joint['name'],
                'urdf_joint_type': best_joint['type'],
                'urdf_functional_group': fg,
                'confidence': round(min(best_score, 0.90), 3),
                'reason': (f'스토퍼-팔렛 전용 매칭: {var["name"]} → {best_joint["name"]} '
                           f'(기능그룹: {fg}, 스트로크: {stroke_mm:.1f}mm)'),
                'value_map': value_map,
            })
            used_joints.add(best_joint['name'])

    return results


def _build_var_code_info(code_relationships: Dict) -> Dict[str, Dict]:
    """코드 관계에서 변수별 구조적 특성 추출.

    키워드가 아닌 코드 구조에서 파생된 변수 특성:
    - feedback_count: 이 출력에 연결된 피드백 센서 수
    - is_toggle: TRUE/FALSE 토글 패턴 존재 여부
    - co_assigned_count: 같은 블록에서 동시 할당되는 출력 수
    - group_size: 코드 연결 컴포넌트 크기
    """
    var_info: dict[str, dict] = {}

    for pou_name, cr in code_relationships.items():
        for out_name, feedbacks in cr.get('output_feedback', {}).items():
            info = var_info.setdefault(out_name, {})
            info['feedback_count'] = len(feedbacks)
            info['has_feedback'] = True

        for out_name in cr.get('toggle_pairs', {}):
            info = var_info.setdefault(out_name, {})
            info['is_toggle'] = True

        for group_vars in cr.get('co_assigned', []):
            for var_name in group_vars:
                info = var_info.setdefault(var_name, {})
                info['co_assigned_count'] = max(
                    info.get('co_assigned_count', 0), len(group_vars)
                )

        for group in cr.get('variable_groups', []):
            for member in group.get('members', []):
                info = var_info.setdefault(member, {})
                info['group_size'] = group['size']
                info['group_type'] = group.get('type', '')

    return var_info


def _apply_code_relationship_mappings(
    code_relationships: Dict, mappings: List[Dict],
    mapped_plc_vars: Set[str], mapped_urdf_joints: Set[str],
    plc_outputs: List[Dict], plc_inputs: List[Dict],
) -> None:
    """코드 본문 분석 결과(변수 관계 그래프)를 사용하여 피드백 센서 및 관련 변수를 자동 매핑.

    하드코딩된 키워드 사전 없이, 순수하게 코드 구조에서 추출한 관계만 사용:
    - output_feedback: 출력 할당 후 조건으로 체크되는 입력 → 피드백 센서
    - variable_groups: Union-Find 연결 컴포넌트 → 같은 물리 장치의 변수들

    충돌 해결: 같은 피드백 센서를 여러 출력이 소유권 주장 시,
    이름 토큰 유사도를 구조적 타이브레이커로 사용 (키워드 사전 불필요).
    """
    # 매핑된 변수 이름 → 매핑 정보 (빠른 조회)
    mapped_by_name: dict[str, dict] = {}
    for m in mappings:
        var_name = m.get('plc_var_name', '') or m.get('plc_variable', '')
        if var_name:
            mapped_by_name[var_name] = m

    # 전체 변수 딕셔너리 (빠른 조회)
    all_vars_by_name: dict[str, dict] = {}
    for v in plc_outputs + plc_inputs:
        all_vars_by_name[v['name']] = v

    for pou_name, cr in code_relationships.items():
        # ── 1단계: output_feedback — 충돌 인식 피드백 센서 매핑 ──
        # 모든 피드백 소유권 주장 수집
        feedback_claims: dict[str, list] = {}  # fb_name → [(out_name, ref_mapping)]
        for out_name, fb_list in cr.get('output_feedback', {}).items():
            ref = mapped_by_name.get(out_name)
            if not ref or not ref.get('urdf_joint', ''):
                continue
            for fb_name in fb_list:
                if fb_name not in feedback_claims:
                    feedback_claims[fb_name] = []
                feedback_claims[fb_name].append((out_name, ref))

        # 충돌 해결 후 매핑
        for fb_name, claims in feedback_claims.items():
            fb_var = all_vars_by_name.get(fb_name)
            if not fb_var:
                continue
            fb_key = _var_key(fb_var)
            if fb_key in mapped_plc_vars:
                continue

            if len(claims) > 1:
                # 충돌: 이름 토큰 유사도로 해결 (키워드 사전 아닌 토큰 교집합)
                fb_tokens = set(_tokenize(fb_name))
                claims.sort(key=lambda c: (
                    -len(fb_tokens & set(_tokenize(c[0]))),  # 공유 토큰 수 (내림차순)
                    -c[1].get('confidence', 0),               # 매핑 신뢰도 (내림차순)
                ))

            best_out, best_ref = claims[0]
            urdf_joint = best_ref.get('urdf_joint', '')

            mappings.append({
                'plc_var_name': fb_name,
                'plc_var_key': fb_key,
                'plc_direction': 'input',
                'plc_type': fb_var.get('type', ''),
                'plc_category': 'SENSOR',
                'urdf_joint': urdf_joint,
                'urdf_sensor': '',
                'confidence': round(best_ref.get('confidence', 0.5) * 0.92, 2),
                'reason': (f'코드 구조 분석: {fb_name}은 {best_out}의 피드백 센서 '
                           f'(코드에서 조건→할당 관계 감지) → {urdf_joint}'),
                'tier': 'B',
                'tier_name': '코드 구조 피드백 센서',
            })
            mapped_plc_vars.add(fb_key)
            mapped_by_name[fb_name] = mappings[-1]

        # ── 2단계: variable_groups — 같은 코드 그룹의 미매핑 변수 자동 매핑 ──
        # 그룹 내 미매핑 변수 → 이름 토큰 유사도 기반으로 가장 가까운 매핑된 변수의 조인트 사용
        for group in cr.get('variable_groups', []):
            members = group.get('members', [])
            # 그룹 내 이미 매핑된 변수 찾기
            group_mapped = [(m, mapped_by_name[m]) for m in members
                            if m in mapped_by_name]
            if not group_mapped:
                continue

            for member in members:
                if member in mapped_by_name:
                    continue
                member_var = all_vars_by_name.get(member)
                if not member_var:
                    continue
                mk = _var_key(member_var)
                if mk in mapped_plc_vars:
                    continue

                # 이름 토큰 유사도로 가장 가까운 매핑된 변수 선택
                member_tokens = set(_tokenize(member))
                best_mapped_name, best_ref = max(
                    group_mapped,
                    key=lambda x: (
                        len(member_tokens & set(_tokenize(x[0]))),
                        x[1].get('confidence', 0),
                    )
                )
                urdf_joint = best_ref.get('urdf_joint', '')
                if not urdf_joint:
                    continue

                is_input = member in group.get('inputs', [])
                mappings.append({
                    'plc_var_name': member,
                    'plc_var_key': mk,
                    'plc_direction': 'input' if is_input else 'output',
                    'plc_type': member_var.get('type', ''),
                    'plc_category': 'SENSOR' if is_input else member_var.get('category', ''),
                    'urdf_joint': urdf_joint,
                    'urdf_sensor': '',
                    'confidence': round(best_ref.get('confidence', 0.5) * 0.88, 2),
                    'reason': (f'코드 그룹 분석: {member}은 '
                               f'{best_ref.get("plc_var_name", "")}과 '
                               f'코드 구조상 같은 그룹 → {urdf_joint}'),
                    'tier': 'B',
                    'tier_name': '코드 구조 그룹 매칭',
                })
                mapped_plc_vars.add(mk)
                mapped_by_name[member] = mappings[-1]


def _apply_prefix_grouping_fallback(
    mappings: List[Dict], mapped_plc_vars: Set[str],
    plc_outputs: List[Dict], plc_inputs: List[Dict],
) -> None:
    """코드 분석 결과가 없을 때만 사용하는 접두사 기반 그룹핑 폴백."""
    prefix_map: dict[str, dict] = {}
    for m in mappings:
        var_name = m.get('plc_var_name', '') or m.get('plc_variable', '')
        parts = var_name.rsplit('_', 1)
        if len(parts) == 2:
            prefix = parts[0]
            if prefix not in prefix_map:
                prefix_map[prefix] = m

    all_plc_vars = plc_outputs + plc_inputs
    for v in all_plc_vars:
        vk = _var_key(v)
        if vk in mapped_plc_vars:
            continue
        var_name = v['name']
        parts = var_name.rsplit('_', 1)
        if len(parts) != 2:
            continue
        prefix = parts[0]
        ref = prefix_map.get(prefix)
        if not ref:
            continue
        suffix = parts[1].lower()
        ref_name = ref.get('plc_var_name', '') or ref.get('plc_variable', '')

        new_mapping = {
            'plc_var_name': var_name,
            'plc_var_key': vk,
            'plc_direction': v.get('direction', 'input' if v in plc_inputs else 'output'),
            'plc_type': v.get('type', ''),
            'plc_category': v.get('category', ''),
            'urdf_joint': ref.get('urdf_joint', ''),
            'urdf_sensor': ref.get('urdf_sensor', ''),
            'confidence': round(ref.get('confidence', 0.5) * 0.85, 2),
            'reason': f"접두사 그룹핑 (폴백): {prefix}_* → {ref_name}과 동일 대상 ({suffix})",
            'tier': 'B',
            'tier_name': '접두사 그룹핑',
        }
        mappings.append(new_mapping)
        mapped_plc_vars.add(vk)


def _var_key(var: Dict) -> str:
    """PLC 변수의 고유 키 생성"""
    return f"{var.get('_pou_name', '')}::{var.get('name', '')}"


def _extract_plc_keywords(var: Dict) -> List[str]:
    """PLC 변수에서 모든 키워드 추출 (이름 토큰 + 분석 키워드)"""
    tokens = _tokenize(var.get('name', ''))
    kw_data = var.get('keywords', {})
    if isinstance(kw_data, dict):
        for kw_list in kw_data.values():
            if isinstance(kw_list, list):
                for k in kw_list:
                    if isinstance(k, dict):
                        tokens.append(k.get('keyword', ''))
                    elif isinstance(k, str):
                        tokens.append(k)
    return tokens


# ══════════════════════════════════════════════
# Tier A: DOC/주석 직접 참조
# ══════════════════════════════════════════════

def _tier_a_doc_matching(plc_vars: List[Dict], urdf_joints: List[Dict], urdf_sensors: List[Dict]) -> List[Dict]:
    """PLC 변수의 DOC/주석에서 URDF 조인트 이름 직접 참조를 검색"""
    results = []
    joint_names = {j['name'].lower(): j for j in urdf_joints}
    sensor_names = {s['link_name'].lower(): s for s in urdf_sensors}

    for var in plc_vars:
        doc = var.get('doc', '') or ''
        comment = var.get('comment', '') or ''
        search_text = f"{doc} {comment}".lower()

        if not search_text.strip():
            continue

        # 조인트 이름 직접 언급 검색
        for jname_lower, joint in joint_names.items():
            if jname_lower in search_text:
                value_map = _value_map_suggestion(var, joint)
                results.append({
                    'plc_var_key': _var_key(var),
                    'plc_var_name': var['name'],
                    'plc_var_type': var.get('type', ''),
                    'plc_category': var.get('category', ''),
                    'plc_pou': var.get('_pou_name', ''),
                    'urdf_joint': joint['name'],
                    'urdf_joint_type': joint['type'],
                    'urdf_functional_group': joint.get('functional_group', ''),
                    'confidence': 0.95,
                    'reason': f'DOC/주석에서 "{joint["name"]}" 직접 참조',
                    'value_map': value_map,
                })
                break

        # 센서 이름 직접 언급 검색
        for sname_lower, sensor in sensor_names.items():
            if sname_lower in search_text:
                results.append({
                    'plc_var_key': _var_key(var),
                    'plc_var_name': var['name'],
                    'plc_var_type': var.get('type', ''),
                    'plc_category': var.get('category', ''),
                    'plc_pou': var.get('_pou_name', ''),
                    'urdf_sensor': sensor['link_name'],
                    'confidence': 0.95,
                    'reason': f'DOC/주석에서 "{sensor["link_name"]}" 직접 참조',
                    'value_map': None,
                })
                break

    return results


# ══════════════════════════════════════════════
# Tier B: 강화된 시맨틱 속성 매칭
# ══════════════════════════════════════════════

def _tier_b_semantic_matching(
    plc_outputs: List[Dict], plc_inputs: List[Dict],
    urdf_joints: List[Dict], urdf_sensors: List[Dict],
    urdf_conveyors: List[Dict], urdf_chains: List[Dict],
    joint_context: Dict,
    all_var_code_info: Optional[Dict] = None,
) -> List[Dict]:
    """v2.0 강화된 시맨틱 속성 기반 매칭"""
    results = []

    # ── 출력 변수 → URDF 조인트 매칭 ──
    scored_pairs = []
    for var in plc_outputs:
        plc_tokens = _tokenize(var.get('name', ''))
        plc_kws = _extract_plc_keywords(var)
        vci = (all_var_code_info or {}).get(var.get('name', ''))

        for joint in urdf_joints:
            ctx = joint_context.get(joint['name'], {})
            score = _compute_semantic_score_v2(var, plc_tokens, plc_kws, joint, urdf_chains, ctx, vci)
            if score > 0.20:
                scored_pairs.append((score, var, joint))

    # 점수 높은 순으로 정렬 후 1:1 매핑 (탐욕적) + 쌍 조인트 특수 처리
    scored_pairs.sort(key=lambda x: -x[0])
    used_vars = set()
    used_joints = set()

    # 먼저 쌍 조인트 처리: 하나의 PLC 변수가 쌍 조인트 모두를 제어할 수 있음
    paired = _detect_paired_joints(urdf_joints)
    pair_matched = set()

    for score, var, joint in scored_pairs:
        vk = _var_key(var)
        jn = joint['name']
        if vk in used_vars or jn in used_joints:
            continue

        # 이 조인트가 쌍의 일부인지 확인
        ctx = joint_context.get(jn, {})
        if ctx.get('paired') and ctx['paired'].get('partner'):
            partner = ctx['paired']['partner']
            pair_key = tuple(sorted([jn, partner]))
            if pair_key not in pair_matched and partner not in used_joints:
                # 쌍 조인트로 매핑 — 두 조인트 동시 매핑
                value_map = _value_map_suggestion(var, joint)
                reason_parts = _explain_match_v2(var, joint, urdf_chains, ctx)
                reason_parts.append(f'쌍 조인트: {jn} & {partner}')

                results.append({
                    'plc_var_key': vk,
                    'plc_var_name': var['name'],
                    'plc_var_type': var.get('type', ''),
                    'plc_category': var.get('category', ''),
                    'plc_pou': var.get('_pou_name', ''),
                    'urdf_joint': jn,
                    'urdf_joint_paired': partner,
                    'urdf_joint_type': joint['type'],
                    'urdf_functional_group': joint.get('functional_group', ''),
                    'confidence': round(min(score + 0.05, 0.95), 3),
                    'reason': ' | '.join(reason_parts),
                    'value_map': value_map,
                })
                used_vars.add(vk)
                used_joints.add(jn)
                used_joints.add(partner)
                pair_matched.add(pair_key)
                continue

        # 일반 1:1 매핑
        value_map = _value_map_suggestion(var, joint)
        reason_parts = _explain_match_v2(var, joint, urdf_chains, ctx)

        results.append({
            'plc_var_key': vk,
            'plc_var_name': var['name'],
            'plc_var_type': var.get('type', ''),
            'plc_category': var.get('category', ''),
            'plc_pou': var.get('_pou_name', ''),
            'urdf_joint': jn,
            'urdf_joint_type': joint['type'],
            'urdf_functional_group': joint.get('functional_group', ''),
            'confidence': round(score, 3),
            'reason': ' | '.join(reason_parts),
            'value_map': value_map,
        })
        used_vars.add(vk)
        used_joints.add(jn)

    # ── 입력 변수 → URDF 센서 매칭 (순서 기반 강화) ──
    # 순서 키워드가 있는 PLC 센서 변수를 X좌표 순으로 정렬된 센서와 매칭
    ORDER_KEYWORDS = {
        'entry': 0, 'start': 0, 'first': 0, 'begin': 0, 'in': 0, 'front': 0,
        'middle': 1, 'mid': 1, 'center': 1, 'between': 1,
        'exit': 2, 'end': 2, 'last': 2, 'out': 2, 'rear': 2, 'back': 2,
    }

    # 센서를 X좌표 기준 정렬 (컨베이어 흐름 방향)
    sensors_with_pos = [(s, s.get('position', [0,0,0])[0]) for s in urdf_sensors]
    sensors_sorted_by_x = sorted(sensors_with_pos, key=lambda sp: sp[1])

    # PLC 센서 변수에서 순서 키워드 추출
    ordered_plc_sensors = []  # (order_idx, var)
    unordered_plc_sensors = []  # (var,)
    for var in plc_inputs:
        plc_tokens = _tokenize(var.get('name', ''))
        plc_order = None
        for pt in plc_tokens:
            if pt in ORDER_KEYWORDS:
                plc_order = ORDER_KEYWORDS[pt]
                break
        if plc_order is not None:
            ordered_plc_sensors.append((plc_order, var))
        else:
            unordered_plc_sensors.append(var)

    used_sensor_vars = set()
    used_sensors = set()

    # 순서 키워드가 있는 변수: X좌표 순서 기반 매칭 (높은 신뢰도)
    if ordered_plc_sensors and sensors_sorted_by_x:
        ordered_plc_sensors.sort(key=lambda x: x[0])
        n_sensors = len(sensors_sorted_by_x)

        for plc_order, var in ordered_plc_sensors:
            vk = _var_key(var)
            if vk in used_sensor_vars:
                continue

            # 순서에 맞는 센서 인덱스 결정
            if n_sensors == 1:
                target_idx = 0
            elif n_sensors == 2:
                target_idx = 0 if plc_order == 0 else 1
            else:  # 3+
                if plc_order == 0:
                    target_idx = 0
                elif plc_order == 2:
                    target_idx = n_sensors - 1
                else:
                    target_idx = n_sensors // 2

            sensor, x_pos = sensors_sorted_by_x[target_idx]
            sn = sensor['link_name']
            if sn in used_sensors:
                # 해당 센서가 이미 사용됐으면 나머지에서 가장 가까운 것 찾기
                for alt_idx in range(n_sensors):
                    alt_sensor, _ = sensors_sorted_by_x[alt_idx]
                    if alt_sensor['link_name'] not in used_sensors:
                        sensor = alt_sensor
                        sn = sensor['link_name']
                        break
                else:
                    continue

            plc_tokens = _tokenize(var.get('name', ''))
            order_name = [k for k, v in ORDER_KEYWORDS.items() if v == plc_order][0]
            results.append({
                'plc_var_key': vk,
                'plc_var_name': var['name'],
                'plc_var_type': var.get('type', ''),
                'plc_category': var.get('category', ''),
                'plc_pou': var.get('_pou_name', ''),
                'urdf_sensor': sn,
                'confidence': round(0.70, 3),
                'reason': f"센서 순서 매칭: {var['name']}({order_name}) → {sn} (X={x_pos:.3f}) | 컨베이어 흐름 순서 기반",
                'value_map': None,
            })
            used_sensor_vars.add(vk)
            used_sensors.add(sn)

    # 순서 키워드 없는 변수: 기존 시맨틱 점수 기반 매칭
    remaining_sensors = [s for s in urdf_sensors if s['link_name'] not in used_sensors]
    remaining_input_vars = [v for v in unordered_plc_sensors if _var_key(v) not in used_sensor_vars]

    sensor_pairs = []
    for var in remaining_input_vars:
        plc_tokens = _tokenize(var.get('name', ''))
        for sensor in remaining_sensors:
            score = _compute_sensor_score_v2(var, plc_tokens, sensor, urdf_joints)
            if score > 0.15:
                sensor_pairs.append((score, var, sensor))

    sensor_pairs.sort(key=lambda x: -x[0])

    for score, var, sensor in sensor_pairs:
        vk = _var_key(var)
        sn = sensor['link_name']
        if vk in used_sensor_vars or sn in used_sensors:
            continue

        results.append({
            'plc_var_key': vk,
            'plc_var_name': var['name'],
            'plc_var_type': var.get('type', ''),
            'plc_category': var.get('category', ''),
            'plc_pou': var.get('_pou_name', ''),
            'urdf_sensor': sn,
            'confidence': round(score, 3),
            'reason': _explain_sensor_match_v2(var, sensor, urdf_joints),
            'value_map': None,
        })
        used_sensor_vars.add(vk)
        used_sensors.add(sn)

    return results


def _compute_semantic_score_v2(var: Dict, plc_tokens: List[str], plc_kws: List[str],
                               joint: Dict, chains: List[Dict], ctx: Dict,
                               var_code_info: Optional[Dict] = None) -> float:
    """v2.0 — 9차원 시맨틱 점수 계산 (코드 구조 기반 강화)"""
    scores = []
    weights = []

    # 1. 키워드 유사도 (PLC ↔ URDF 조인트 + child/parent 링크 키워드)
    urdf_tokens = joint.get('keywords', [])
    child_tokens = _tokenize(joint.get('child_link', ''))
    parent_tokens = _tokenize(joint.get('parent_link', ''))
    # 컨텍스트 키워드도 포함
    ctx_tokens = ctx.get('parent_func_keywords', []) + ctx.get('child_func_keywords', [])
    all_urdf_tokens = list(set(urdf_tokens + child_tokens + parent_tokens + ctx_tokens))

    kw_sim = _keyword_similarity(plc_tokens + plc_kws, all_urdf_tokens)
    scores.append(kw_sim)
    weights.append(3.0)

    # 2. 기능 그룹 매칭 (강화: 컨베이어 vs slide 구분)
    func_score = _functional_group_score(plc_tokens + plc_kws, joint.get('functional_group'), joint)
    scores.append(func_score)
    weights.append(2.5)

    # 3. 데이터 타입 호환성
    type_score = _type_compatibility_score(var, joint)
    scores.append(type_score)
    weights.append(1.5)

    # 4. 조인트 타입 친화도 (키워드 기반)
    jtype_affinity = 0.5
    for kw in plc_tokens + plc_kws:
        preferred = KEYWORD_JOINT_TYPE_AFFINITY.get(kw)
        if preferred is not None:
            if preferred == joint['type']:
                jtype_affinity = max(jtype_affinity, 0.9)
            elif preferred is None:
                jtype_affinity = max(jtype_affinity, 0.6)
        elif preferred is not None and preferred != joint['type']:
            jtype_affinity = min(jtype_affinity, 0.3)

    scores.append(jtype_affinity)
    weights.append(1.0)

    # 5. 숫자 인덱스 매칭
    plc_idx = _extract_numeric_index(var.get('name', ''))
    urdf_idx = _extract_numeric_index(joint['name'])
    idx_score = 0.5
    if plc_idx is not None and urdf_idx is not None:
        if plc_idx == urdf_idx:
            idx_score = 0.9
    scores.append(idx_score)
    weights.append(0.5)

    # 6. [NEW] 운동학적 체인 위치 매칭
    chain_score = 0.5
    chain_info = ctx.get('chain')
    if chain_info:
        # PLC 이름에서 축 번호 추출 (rAxis1 → 1, rJ2Val → 2)
        plc_axis_idx = None
        for token in plc_tokens:
            m = re.match(r'^(?:j|axis|a)(\d+)$', token)
            if m:
                plc_axis_idx = int(m.group(1))
                break
        if plc_axis_idx is not None:
            # 0-indexed 체인 위치와 비교
            expected_pos = plc_axis_idx - 1
            actual_pos = chain_info['chain_idx']
            if expected_pos == actual_pos:
                chain_score = 0.95
            elif abs(expected_pos - actual_pos) == 1:
                chain_score = 0.6
    scores.append(chain_score)
    weights.append(1.5)

    # 7. [NEW] 쌍 조인트 보너스 (gripper 변수 + 쌍 조인트)
    pair_score = 0.5
    plc_func_groups = set()
    for kw in plc_kws:
        plc_func_groups.update(PLC_TO_URDF_FUNCTIONAL_MAP.get(kw, []))
    if ctx.get('paired'):
        pair_label = ctx['paired'].get('pair_label', '')
        # PLC 변수가 gripper/clamp 키워드 가지면 gripper_pair과 높은 매칭
        if 'gripper' in plc_func_groups and 'gripper' in pair_label:
            pair_score = 0.9
        elif 'pusher' in plc_func_groups and 'pusher' in pair_label:
            pair_score = 0.85
        elif plc_func_groups & {'slide', 'gripper', 'pusher'}:
            pair_score = 0.7
        # 스토퍼/팔렛 변수가 그리퍼 쌍에 매핑되면 강한 페널티
        elif plc_func_groups & {'stopper', 'pallet'} and 'gripper' in pair_label:
            pair_score = 0.05
    scores.append(pair_score)
    weights.append(1.0)

    # 8. 코드 구조 기반 액추에이터 특성 점수
    # 키워드가 아닌 코드 동작(토글/피드백)으로 액추에이터 유형 추론
    code_struct_score = 0.5
    limits = joint.get('limits', {})
    if limits and joint['type'] == 'prismatic':
        stroke_mm = abs(limits.get('upper', 0) - limits.get('lower', 0)) * 1000
        if var_code_info:
            # 코드 분석 결과 기반 점수 (키워드 불필요)
            n_feedback = var_code_info.get('feedback_count', 0)
            is_toggle = var_code_info.get('is_toggle', False)

            if n_feedback >= 2 and is_toggle:
                # 이중 피드백 + 토글 = 실린더/솔레노이드 (확장/수축 감지)
                # → 큰 스트로크 조인트 선호 (스토퍼, 리프터 등)
                if stroke_mm >= 50:
                    code_struct_score = 0.95
                elif stroke_mm >= 20:
                    code_struct_score = 0.6
                else:
                    code_struct_score = 0.15
            elif n_feedback == 0 and not is_toggle:
                # 피드백 없음 + 비토글 = 그리퍼/클램프 (단순 ON/OFF)
                # → 작은 스트로크 조인트 선호
                if stroke_mm <= 30:
                    code_struct_score = 0.85
                elif stroke_mm >= 100:
                    code_struct_score = 0.3
            elif n_feedback == 1:
                code_struct_score = 0.6
        else:
            # 코드 분석 없을 때만 키워드 기반 폴백
            if plc_func_groups & {'stopper', 'pallet'}:
                if stroke_mm >= 50:
                    code_struct_score = 0.9
                elif stroke_mm <= 20:
                    code_struct_score = 0.2
            elif plc_func_groups & {'gripper'}:
                if stroke_mm <= 30:
                    code_struct_score = 0.85
                elif stroke_mm >= 100:
                    code_struct_score = 0.3
    scores.append(code_struct_score)
    weights.append(2.0)

    # 9. 구조적 불일치 감지 (코드 그룹 + URDF 구조 기반)
    struct_mismatch_score = 0.5
    j_fg = joint.get('functional_group', '') or ''
    if var_code_info:
        n_feedback = var_code_info.get('feedback_count', 0)
        is_toggle = var_code_info.get('is_toggle', False)
        # 이중 피드백 토글 액추에이터가 그리퍼 쌍에 연결 → 불일치
        if n_feedback >= 2 and is_toggle and ctx.get('paired'):
            pair_label = ctx['paired'].get('pair_label', '')
            if 'gripper' in pair_label:
                struct_mismatch_score = 0.0
        # 피드백 없는 단순 출력이 큰 스트로크 단독 조인트에 연결 → 약한 불일치
        elif n_feedback == 0 and j_fg in ('pallet', 'stopper'):
            struct_mismatch_score = 0.25
    else:
        # 코드 분석 없을 때만 키워드 기반 폴백
        if plc_func_groups & {'stopper', 'pallet'} and j_fg == 'gripper':
            struct_mismatch_score = 0.0
        elif plc_func_groups & {'gripper'} and j_fg in ('stopper', 'pallet'):
            struct_mismatch_score = 0.0
        elif plc_func_groups & {'conveyor'} and j_fg == 'robot_arm':
            struct_mismatch_score = 0.0
    scores.append(struct_mismatch_score)
    weights.append(2.0)

    # 가중 평균
    total = sum(s * w for s, w in zip(scores, weights))
    total_weight = sum(weights)
    return total / total_weight if total_weight > 0 else 0


def _compute_sensor_score_v2(var: Dict, plc_tokens: List[str],
                             sensor: Dict, urdf_joints: List[Dict]) -> float:
    """v2.0 — 강화된 센서 점수 계산 (위치 기반 추론 포함)"""
    scores = []
    weights = []

    # 1. 키워드 유사도
    sensor_tokens = _tokenize(sensor.get('link_name', ''))
    kw_sim = _keyword_similarity(plc_tokens, sensor_tokens)
    scores.append(kw_sim)
    weights.append(3.0)

    # 2. 센서 카테고리 확인
    category = var.get('category', '')
    if category == 'SENSOR':
        scores.append(0.9)
    elif 'INPUT' in category:
        scores.append(0.5)
    else:
        scores.append(0.2)
    weights.append(2.0)

    # 3. 숫자 인덱스 매칭
    plc_idx = _extract_numeric_index(var.get('name', ''))
    sensor_idx = _extract_numeric_index(sensor.get('link_name', ''))
    if plc_idx is not None and sensor_idx is not None and plc_idx == sensor_idx:
        scores.append(0.9)
    else:
        scores.append(0.3)
    weights.append(1.5)

    # 4. 센서 이름 공통 접두사 매칭
    prefix_score = 0.3
    for pt in plc_tokens:
        for st in sensor_tokens:
            if pt == st and pt not in ('b', 'i', 'r', 'w', 'sensor', 'inp'):
                prefix_score = 0.8
                break
            if len(pt) > 3 and len(st) > 3 and pt[:3] == st[:3]:
                prefix_score = max(prefix_score, 0.5)
    scores.append(prefix_score)
    weights.append(1.0)

    # 5. 순서 기반 추론 — Entry/Middle/Exit 같은 순서 키워드와 센서 X좌표 순서 매칭
    order_score = 0.4
    ORDER_KEYWORDS = {
        'entry': 0, 'start': 0, 'first': 0, 'begin': 0, 'in': 0, 'front': 0,
        'middle': 1, 'mid': 1, 'center': 1, 'between': 1,
        'exit': 2, 'end': 2, 'last': 2, 'out': 2, 'rear': 2, 'back': 2,
    }
    plc_order = None
    for pt in plc_tokens:
        if pt in ORDER_KEYWORDS:
            plc_order = ORDER_KEYWORDS[pt]
            break
    if plc_order is not None:
        # 센서들을 X좌표 기준 정렬하여 순서 결정
        all_sensor_positions = []
        for s in urdf_joints:  # urdf_joints는 여기서 센서 리스트로도 사용
            pass
        sensor_pos = sensor.get('position')
        if sensor_pos:
            sensor_x = sensor_pos[0]
            # Entry(0)=가장 작은 X, Exit(2)=가장 큰 X 로 추정 (컨베이어 방향)
            order_score = 0.4  # 기본값 유지, 아래 _tier_b에서 순서 매칭 수행
    scores.append(order_score)
    weights.append(0.5)

    total = sum(s * w for s, w in zip(scores, weights))
    total_weight = sum(weights)
    return total / total_weight if total_weight > 0 else 0


def _explain_match_v2(var: Dict, joint: Dict, chains: List[Dict], ctx: Dict) -> List[str]:
    """v2.0 매칭 이유 설명 생성"""
    reasons = []
    plc_tokens = _tokenize(var.get('name', ''))
    urdf_tokens = joint.get('keywords', []) + _tokenize(joint.get('child_link', ''))

    # 공통 키워드
    common = set(plc_tokens) & set(urdf_tokens)
    if common:
        reasons.append(f"공통 키워드: {', '.join(common)}")

    # 기능 그룹
    fg = joint.get('functional_group', '')
    if fg:
        reasons.append(f"기능 그룹: {fg}")

    # 조인트 타입
    reasons.append(f"조인트: {joint['type']}")

    # 체인 위치
    chain_info = ctx.get('chain')
    if chain_info:
        pos = chain_info['chain_idx']
        total = chain_info['chain_length']
        reasons.append(f"체인 위치: {pos+1}/{total}")

    # 쌍 조인트
    if ctx.get('paired'):
        reasons.append(f"쌍: {ctx['paired'].get('partner', '?')}")

    # 운동학적 체인
    for chain in chains:
        if joint['name'] in chain.get('joints', []):
            reasons.append(f"체인: {' → '.join(chain['joints'][:4])}{'...' if len(chain['joints']) > 4 else ''}")
            break

    return reasons if reasons else ['속성 기반 매칭']


def _explain_sensor_match_v2(var: Dict, sensor: Dict, urdf_joints: List[Dict]) -> str:
    """v2.0 센서 매칭 이유 설명"""
    parts = [f"센서: {sensor['link_name']}"]
    plc_tokens = _tokenize(var.get('name', ''))
    sensor_tokens = _tokenize(sensor.get('link_name', ''))
    common = set(plc_tokens) & set(sensor_tokens)
    if common:
        parts.append(f"공통 키워드: {', '.join(common)}")
    pos = sensor.get('position')
    if pos:
        parts.append(f"위치: [{pos[0]:.3f}, {pos[1]:.3f}, {pos[2]:.3f}]")
    parent = sensor.get('parent_link', '')
    if parent:
        parts.append(f"parent: {parent}")
    return ' | '.join(parts)


# ══════════════════════════════════════════════
# Tier C: 강화된 추론 매칭
# ══════════════════════════════════════════════

def _tier_c_inference_matching(
    plc_outputs: List[Dict], plc_inputs: List[Dict],
    urdf_joints: List[Dict], urdf_sensors: List[Dict],
    joint_context: Dict, urdf_conveyors: List[Dict]
) -> List[Dict]:
    """v2.0 — 강화된 추론 매칭 (카테고리+기능 그룹+체인 위치 기반)"""
    results = []
    used_joints = set()
    used_sensors = set()

    # 조인트를 기능 그룹별로 분류
    grouped_joints = {}
    for j in urdf_joints:
        fg = j.get('functional_group', 'unknown') or 'unknown'
        if fg not in grouped_joints:
            grouped_joints[fg] = []
        grouped_joints[fg].append(j)

    for var in plc_outputs:
        category = var.get('category', '')
        plc_tokens = _tokenize(var.get('name', ''))
        plc_kws = _extract_plc_keywords(var)

        # PLC 키워드에서 기능 그룹 후보 추론
        plc_func_groups = set()
        for kw in plc_kws:
            plc_func_groups.update(PLC_TO_URDF_FUNCTIONAL_MAP.get(kw, []))

        best_joint = None
        best_score = 0

        for joint in urdf_joints:
            if joint['name'] in used_joints:
                continue

            score = 0
            j_fg = joint.get('functional_group', '') or ''
            ctx = joint_context.get(joint['name'], {})

            # 1. 카테고리-조인트 타입 친화도
            if category == 'ACTUATOR':
                if joint['type'] in ('revolute', 'continuous'):
                    score += 0.25
                elif joint['type'] == 'prismatic':
                    score += 0.20
            elif category == 'DIGITAL_OUTPUT':
                if joint['type'] == 'prismatic':
                    score += 0.20
                elif joint['type'] in ('revolute', 'continuous'):
                    score += 0.10

            # 2. 기능 그룹 매칭 (추론된)
            if j_fg and j_fg in plc_func_groups:
                score += 0.25

            # 3. 체인 위치 기반 추론
            if ctx.get('chain'):
                chain_info = ctx['chain']
                if 'robot_arm' in plc_func_groups and 'robot_arm' in chain_info.get('chain_groups', []):
                    score += 0.15

            # 4. 쌍 조인트 + gripper 키워드 보너스
            if ctx.get('paired') and 'gripper' in plc_func_groups:
                score += 0.10

            # 5. 부분 키워드 매칭 (약한 보너스)
            for pt in plc_tokens:
                for ut in joint.get('keywords', []):
                    if len(pt) > 2 and len(ut) > 2 and pt[:3] == ut[:3]:
                        score += 0.05
                        break

            if score > best_score:
                best_score = score
                best_joint = joint

        if best_joint and best_score > 0.15:
            value_map = _value_map_suggestion(var, best_joint)
            fg = best_joint.get('functional_group', '')

            reason_parts = ['추론 매칭']
            if fg:
                reason_parts.append(f'기능 그룹: {fg}')
            if plc_func_groups:
                reason_parts.append(f'PLC 추론: {", ".join(plc_func_groups)}')
            reason_parts.append('수동 확인 필요')

            results.append({
                'plc_var_key': _var_key(var),
                'plc_var_name': var['name'],
                'plc_var_type': var.get('type', ''),
                'plc_category': var.get('category', ''),
                'plc_pou': var.get('_pou_name', ''),
                'urdf_joint': best_joint['name'],
                'urdf_joint_type': best_joint['type'],
                'urdf_functional_group': fg,
                'confidence': round(min(best_score, 0.45), 3),
                'reason': ' | '.join(reason_parts),
                'value_map': value_map,
            })
            used_joints.add(best_joint['name'])

    # 센서 입력 추론 매칭 (강화)
    sensor_candidates = [s for s in urdf_sensors if s['link_name'] not in used_sensors]
    for var in plc_inputs:
        if not sensor_candidates:
            break
        category = var.get('category', '')
        if category not in ('SENSOR', 'DIGITAL_INPUT', 'ANALOG_INPUT'):
            continue

        # 가장 적합한 센서 찾기 (키워트 매칭 시도)
        plc_tokens = _tokenize(var.get('name', ''))
        best_sensor = None
        best_score = 0

        for sensor in sensor_candidates:
            score = 0.15  # 기본 점수
            sensor_tokens = _tokenize(sensor.get('link_name', ''))

            # 숫자 매칭
            plc_idx = _extract_numeric_index(var.get('name', ''))
            sensor_idx = _extract_numeric_index(sensor.get('link_name', ''))
            if plc_idx is not None and sensor_idx is not None and plc_idx == sensor_idx:
                score += 0.15

            # 토큰 부분 매칭
            for pt in plc_tokens:
                for st in sensor_tokens:
                    if len(pt) > 2 and len(st) > 2 and pt[:3] == st[:3]:
                        score += 0.05
                        break

            if score > best_score:
                best_score = score
                best_sensor = sensor

        if best_sensor:
            results.append({
                'plc_var_key': _var_key(var),
                'plc_var_name': var['name'],
                'plc_var_type': var.get('type', ''),
                'plc_category': category,
                'plc_pou': var.get('_pou_name', ''),
                'urdf_sensor': best_sensor['link_name'],
                'confidence': round(min(best_score, 0.40), 3),
                'reason': f'센서 추론 매칭: {best_sensor["link_name"]} | 수동 확인 필요',
                'value_map': None,
            })
            sensor_candidates = [s for s in sensor_candidates if s['link_name'] != best_sensor['link_name']]
            used_sensors.add(best_sensor['link_name'])

    return results


# ══════════════════════════════════════════════
# Multi-FB 통합 매핑
# ══════════════════════════════════════════════

def generate_mapping_multi(plc_analyses: List[Dict], urdf_analysis: Dict, *, skip_doc: bool = False) -> Dict:
    """
    여러 PLC FB의 분석 결과를 통합하여 하나의 URDF에 매핑.
    각 FB의 변수를 모아서 통합 매핑 실행.
    """
    # 통합 PLC 분석 결과 구축
    merged = {
        'file': 'multi_fb_merged',
        'pous': [],
        'summary': {
            'total_variables': 0,
            'mappable_outputs_count': 0,
            'mappable_inputs_count': 0,
            'required_physical_devices': set(),
        }
    }

    fb_names = []
    for analysis in plc_analyses:
        for pou in analysis.get('pous', []):
            merged['pous'].append(pou)
            fb_names.append(pou.get('pou_name', ''))

        summary = analysis.get('summary', {})
        merged['summary']['total_variables'] += summary.get('total_variables', 0)
        merged['summary']['mappable_outputs_count'] += summary.get('mappable_outputs_count', 0)
        merged['summary']['mappable_inputs_count'] += summary.get('mappable_inputs_count', 0)
        devices = summary.get('required_physical_devices', [])
        if isinstance(devices, (set, list)):
            merged['summary']['required_physical_devices'].update(devices)

    merged['summary']['required_physical_devices'] = list(merged['summary']['required_physical_devices'])

    # 통합 매핑 실행
    mapping_result = generate_mapping(merged, urdf_analysis, skip_doc=skip_doc)

    # FB별 매핑 요약 추가
    fb_summary = {}
    for m in mapping_result.get('mappings', []):
        pou = m.get('plc_pou', '')
        if pou not in fb_summary:
            fb_summary[pou] = {'count': 0, 'high': 0, 'medium': 0, 'low': 0}
        fb_summary[pou]['count'] += 1
        conf = m.get('confidence', 0)
        if conf >= 0.7:
            fb_summary[pou]['high'] += 1
        elif conf >= 0.4:
            fb_summary[pou]['medium'] += 1
        else:
            fb_summary[pou]['low'] += 1

    mapping_result['summary']['fb_names'] = fb_names
    mapping_result['summary']['fb_count'] = len(fb_names)
    mapping_result['summary']['fb_mapping_summary'] = fb_summary

    return mapping_result


def export_config_json(mapping_result: Dict, urdf_analysis: Dict) -> Dict:
    """매핑 결과를 config.json 형식으로 내보내기"""
    axes = []
    for m in mapping_result.get('mappings', []):
        if not m.get('urdf_joint'):
            continue

        # URDF 조인트 정보 찾기
        joint = None
        for j in urdf_analysis.get('movable_joints', []):
            if j['name'] == m['urdf_joint']:
                joint = j
                break

        # 컨베이어 링크인 경우
        if not joint and m.get('urdf_joint_type') == 'conveyor_link':
            axis_entry = {
                'id': m['urdf_joint'],
                'type': 'conveyor_link',
                'display_name': f"{m['plc_var_name']} → {m['urdf_joint']}",
                'plc_variable': m['plc_var_name'],
                'plc_type': m.get('plc_var_type', ''),
                'confidence': m.get('confidence', 0),
                'mapping_tier': m.get('tier', ''),
            }
            if m.get('value_map'):
                axis_entry['value_map'] = m['value_map']
            axes.append(axis_entry)
            continue

        if not joint:
            continue

        axis_entry = {
            'id': joint['name'],
            'type': joint['type'],
            'axis': joint.get('primary_axis', 'z'),
            'unit': joint.get('unit', 'm'),
            'display_name': f"{m['plc_var_name']} → {joint['name']}",
            'plc_variable': m['plc_var_name'],
            'plc_type': m.get('plc_var_type', ''),
            'confidence': m.get('confidence', 0),
            'mapping_tier': m.get('tier', ''),
        }

        # 쌍 조인트 정보
        if m.get('urdf_joint_paired'):
            axis_entry['paired_joint'] = m['urdf_joint_paired']

        if joint.get('limits'):
            axis_entry['range'] = [joint['limits']['lower'], joint['limits']['upper']]
            axis_entry['default'] = joint['limits']['lower']

        if m.get('value_map'):
            axis_entry['value_map'] = m['value_map']

        axes.append(axis_entry)

    # 센서 매핑
    sensors = []
    for m in mapping_result.get('mappings', []):
        if not m.get('urdf_sensor'):
            continue
        sensors.append({
            'id': m['urdf_sensor'],
            'type': 'sensor',
            'plc_variable': m['plc_var_name'],
            'plc_type': m.get('plc_var_type', ''),
            'confidence': m.get('confidence', 0),
            'mapping_tier': m.get('tier', ''),
        })

    return {
        'device_id': 'auto_mapped',
        'device_type': 'auto_generated',
        'display_name': urdf_analysis.get('robot_name', 'Unknown Robot'),
        'joints': {'axes': axes},
        'sensors': sensors,
    }
