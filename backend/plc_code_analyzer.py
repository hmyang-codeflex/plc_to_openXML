"""
PLC Code Body Analyzer — PLCopen XML의 코드 본문에서 변수 관계 그래프 추출

키워드 사전이나 하드코딩 없이, 순수하게 코드 구조만으로:
  1. 출력→피드백 센서 관계 (같은 블록에서 출력 할당 후 입력 조건 체크)
  2. 동시 제어 그룹 (같은 CASE 스텝에서 함께 할당되는 출력들)
  3. 반전 패쌍 (한 스텝에서 TRUE, 다른 스텝에서 FALSE)
  4. 순서 의존성 (스텝 진행 순서)
"""

import re
import xml.etree.ElementTree as ET
from typing import Dict, List, Set, Tuple, Optional
from collections import defaultdict


def extract_code_body(plcopen_xml: str) -> Dict[str, str]:
    """PLCopen XML에서 POU별 코드 본문(ST) 추출.
    
    Returns: {pou_name: code_text}
    """
    # 네임스페이스 처리
    ns = {
        'pp': 'http://www.plcopen.org/xml/tc6_0201',
        'xhtml': 'http://www.w3.org/1999/xhtml',
    }

    result = {}
    try:
        root = ET.fromstring(plcopen_xml)
    except ET.ParseError:
        return result

    # 네임스페이스 있는 경우
    for pou in root.findall('.//pp:pou', ns):
        name = pou.attrib.get('name', '')
        body = pou.find('.//pp:body/pp:ST', ns)
        if body is not None:
            code = _extract_text(body)
            if code:
                result[name] = code

    # 네임스페이스 없는 경우
    if not result:
        for pou in root.iter():
            if pou.tag.endswith('}pou') or pou.tag == 'pou':
                name = pou.attrib.get('name', '')
                for child in pou.iter():
                    tag = child.tag.split('}')[-1] if '}' in child.tag else child.tag
                    if tag == 'ST':
                        code = _extract_text(child)
                        if code:
                            result[name] = code

    return result


def _extract_text(element) -> str:
    """XML 엘리먼트에서 모든 텍스트 콘텐츠 추출"""
    texts = []
    if element.text:
        texts.append(element.text)
    for child in element:
        texts.append(_extract_text(child))
        if child.tail:
            texts.append(child.tail)
    return ''.join(texts)


def analyze_code_relationships(code: str, known_inputs: Set[str],
                                known_outputs: Set[str]) -> Dict:
    """SCL 코드 본문에서 변수 관계 추출.
    
    Args:
        code: SCL 구조적 텍스트 코드
        known_inputs: POU 입력 변수 이름 집합
        known_outputs: POU 출력 변수 이름 집합
    
    Returns:
        {
            'output_feedback': {output_name: [feedback_input_names]},
            'co_assigned': [[var1, var2, ...], ...],  # 같은 블록 동시 할당
            'toggle_pairs': {output: {'true_step': N, 'false_step': M}},
            'step_sequence': [step1, step2, ...],
            'step_vars': {step: {'outputs': set, 'inputs': set}},
            'variable_groups': [{members: [...], type: 'actuator_sensor_pair'}, ...]
        }
    """
    # 주석 제거 (// 한 줄 주석, (* 블록 주석 *))
    clean_code = _strip_comments(code)

    # CASE 블록 파싱
    steps = _parse_case_steps(clean_code)

    # IF/ELSIF 블록 파싱 (CASE 외부)
    non_case_blocks = _parse_if_blocks(clean_code)

    # 전체 변수 이름 (대소문자 무시)
    inputs_lower = {v.lower(): v for v in known_inputs}
    outputs_lower = {v.lower(): v for v in known_outputs}

    # 1. 각 블록에서 출력 할당과 조건 입력 추출
    output_feedback = defaultdict(set)  # output → {feedback inputs}
    co_assigned = []  # 동시 할당 그룹
    toggle_pairs = defaultdict(dict)  # output → {True: step, False: step}
    step_sequence = []
    step_vars = {}

    for step_id, step_code in steps.items():
        step_sequence.append(step_id)

        # 이 스텝에서 할당되는 출력
        assigned_outputs = _find_assignments(step_code, outputs_lower)
        # 이 스텝에서 조건으로 사용되는 입력
        condition_inputs = _find_conditions(step_code, inputs_lower)

        step_vars[step_id] = {
            'outputs': set(assigned_outputs.keys()),
            'inputs': condition_inputs,
        }

        # 동시 할당 그룹
        if len(assigned_outputs) > 1:
            co_assigned.append(list(assigned_outputs.keys()))

        # 출력→피드백 관계: 같은 블록에서 출력 할당 후 입력 체크
        for out_name in assigned_outputs:
            for in_name in condition_inputs:
                output_feedback[out_name].add(in_name)

        # 토글 패턴: 출력이 TRUE로 할당 vs FALSE로 할당
        for out_name, values in assigned_outputs.items():
            for val in values:
                if val is True:
                    toggle_pairs[out_name]['true_steps'] = \
                        toggle_pairs[out_name].get('true_steps', []) + [step_id]
                elif val is False:
                    toggle_pairs[out_name]['false_steps'] = \
                        toggle_pairs[out_name].get('false_steps', []) + [step_id]

    # CASE 외 블록도 분석
    for block_code in non_case_blocks:
        assigned_outputs = _find_assignments(block_code, outputs_lower)
        condition_inputs = _find_conditions(block_code, inputs_lower)
        for out_name in assigned_outputs:
            for in_name in condition_inputs:
                output_feedback[out_name].add(in_name)
        if len(assigned_outputs) > 1:
            co_assigned.append(list(assigned_outputs.keys()))

    # 2. 변수 그룹 생성 (관계 그래프에서 연결 컴포넌트)
    variable_groups = _build_variable_groups(
        output_feedback, co_assigned, toggle_pairs,
        inputs_lower, outputs_lower
    )

    # dict로 변환
    of_dict = {k: list(v) for k, v in output_feedback.items()}
    tp_dict = dict(toggle_pairs)

    return {
        'output_feedback': of_dict,
        'co_assigned': co_assigned,
        'toggle_pairs': tp_dict,
        'step_sequence': step_sequence,
        'step_vars': {k: {'outputs': list(v['outputs']),
                          'inputs': list(v['inputs'])}
                      for k, v in step_vars.items()},
        'variable_groups': variable_groups,
    }


def _strip_comments(code: str) -> str:
    """SCL 코드에서 주석 제거"""
    # (* ... *) 블록 주석
    code = re.sub(r'\(\*.*?\*\)', '', code, flags=re.DOTALL)
    # // 한 줄 주석
    code = re.sub(r'//[^\n]*', '', code)
    return code


def _parse_case_steps(code: str) -> Dict[int, str]:
    """CASE ... OF 블록에서 개별 스텝 추출.
    
    Returns: {step_number: step_code_text}
    """
    steps = {}

    # CASE ... OF 블록 찾기
    case_match = re.search(
        r'CASE\s+\w+\s+OF\b(.*?)END_CASE',
        code, re.DOTALL | re.IGNORECASE
    )
    if not case_match:
        return steps

    case_body = case_match.group(1)

    # 각 step label 찾기: "N:" 패턴 (숫자: 로 시작)
    step_pattern = re.compile(r'(?:^|\n)\s*(\d+)\s*:', re.MULTILINE)
    matches = list(step_pattern.finditer(case_body))

    for i, m in enumerate(matches):
        step_num = int(m.group(1))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(case_body)
        step_code = case_body[start:end].strip()
        steps[step_num] = step_code

    return steps


def _parse_if_blocks(code: str) -> List[str]:
    """CASE 외부의 IF 블록들 추출"""
    blocks = []

    # CASE 블록 제거한 나머지
    remaining = re.sub(
        r'CASE\s+\w+\s+OF\b.*?END_CASE',
        '', code, flags=re.DOTALL | re.IGNORECASE
    )

    # IF ... END_IF 블록 추출
    if_pattern = re.compile(
        r'IF\b(.*?)END_IF', re.DOTALL | re.IGNORECASE
    )
    for m in if_pattern.finditer(remaining):
        blocks.append(m.group(1))

    return blocks


def _find_assignments(code: str, known_vars: Dict[str, str]) -> Dict[str, List]:
    """코드 블록에서 알려진 변수의 할당문 추출.
    
    Returns: {original_var_name: [assigned_values]}
    """
    result = defaultdict(list)

    # 패턴: variable := value;
    assign_pattern = re.compile(
        r'(\w+)\s*:=\s*([^;]+);', re.IGNORECASE
    )

    for m in assign_pattern.finditer(code):
        var_name = m.group(1)
        value_str = m.group(2).strip()

        original = known_vars.get(var_name.lower())
        if original is None:
            continue

        # 값 해석
        if value_str.upper() == 'TRUE':
            result[original].append(True)
        elif value_str.upper() == 'FALSE':
            result[original].append(False)
        else:
            result[original].append(value_str)

    return dict(result)


def _find_conditions(code: str, known_vars: Dict[str, str]) -> Set[str]:
    """코드 블록에서 IF/ELSIF 조건에 사용된 알려진 변수 추출."""
    found = set()

    # IF ... THEN 패턴
    cond_pattern = re.compile(
        r'(?:IF|ELSIF|WHILE|UNTIL)\b\s+(.*?)\s+THEN\b',
        re.IGNORECASE | re.DOTALL
    )

    for m in cond_pattern.finditer(code):
        condition = m.group(1)
        # 조건식 내에서 변수 이름 추출
        tokens = re.findall(r'\b(\w+)\b', condition)
        for token in tokens:
            original = known_vars.get(token.lower())
            if original:
                found.add(original)

    return found


def _build_variable_groups(
    output_feedback: Dict[str, Set[str]],
    co_assigned: List[List[str]],
    toggle_pairs: Dict[str, Dict],
    inputs_lower: Dict[str, str],
    outputs_lower: Dict[str, str],
) -> List[Dict]:
    """관계 그래프에서 연결 컴포넌트(변수 그룹) 추출.
    
    Union-Find로 관련 변수들을 그룹화.
    """
    # 모든 변수를 노드로
    all_vars = set(outputs_lower.values()) | set(inputs_lower.values())
    parent = {v: v for v in all_vars}

    def find(x):
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    # 1. 출력→피드백 센서 관계로 연결
    for out_name, feedbacks in output_feedback.items():
        for fb in feedbacks:
            union(out_name, fb)

    # 2. 동시 할당으로 연결
    for group in co_assigned:
        for i in range(1, len(group)):
            union(group[0], group[i])

    # 3. 토글 패턴으로 연결 (같은 출력은 이미 자기 자신)
    # toggle_pairs의 키는 이미 출력이므로 추가 union 불필요

    # 그룹별로 분류
    groups_map = defaultdict(set)
    for v in all_vars:
        root = find(v)
        groups_map[root].add(v)

    # 그룹 정보 구축
    result = []
    outputs_set = set(outputs_lower.values())
    inputs_set = set(inputs_lower.values())

    for root, members in groups_map.items():
        if len(members) < 2:
            continue  # 고립 변수는 제외

        group_outputs = members & outputs_set
        group_inputs = members & inputs_set

        # 그룹 타입 추론
        if group_outputs and group_inputs:
            group_type = 'actuator_sensor_pair'
        elif group_outputs:
            group_type = 'co_controlled_outputs'
        elif group_inputs:
            group_type = 'co_checked_inputs'
        else:
            group_type = 'unknown'

        # 피드백 관계 상세
        feedback_edges = []
        for out_name in group_outputs:
            fbs = output_feedback.get(out_name, set())
            for fb in fbs:
                if fb in members:
                    feedback_edges.append({
                        'output': out_name,
                        'feedback_input': fb,
                        'relationship': 'feedback_sensor',
                    })

        # 토글 정보
        toggle_info = {}
        for out_name in group_outputs:
            tp = toggle_pairs.get(out_name)
            if tp:
                toggle_info[out_name] = tp

        result.append({
            'members': sorted(members),
            'outputs': sorted(group_outputs),
            'inputs': sorted(group_inputs),
            'type': group_type,
            'feedback_edges': feedback_edges,
            'toggle_info': toggle_info,
            'size': len(members),
        })

    # 크기 내림차순 정렬
    result.sort(key=lambda g: -g['size'])

    return result


def analyze_plcopen_code_body(plcopen_xml: str,
                               pou_vars: Dict[str, Dict[str, List[str]]]) -> Dict:
    """PLCopen XML 코드 본문 분석의 메인 진입점.
    
    Args:
        plcopen_xml: PLCopen XML 전체 문자열
        pou_vars: {pou_name: {'inputs': [var_names], 'outputs': [var_names]}}
    
    Returns:
        {pou_name: analysis_result} — analyze_code_relationships()의 결과
    """
    bodies = extract_code_body(plcopen_xml)
    results = {}

    for pou_name, code in bodies.items():
        var_info = pou_vars.get(pou_name, {})
        known_inputs = set(var_info.get('inputs', []))
        known_outputs = set(var_info.get('outputs', []))

        if not known_inputs and not known_outputs:
            continue

        analysis = analyze_code_relationships(code, known_inputs, known_outputs)
        results[pou_name] = analysis

    return results
