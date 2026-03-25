"""
URDF Parser — URDF 파일에서 조인트/링크 시맨틱 정보 추출
Phase 2 Step 2: PLCopen XML ↔ URDF 매핑용
"""

import xml.etree.ElementTree as ET
import re
import math
from typing import Dict, List, Optional, Tuple


# ── 링크 이름에서 기능 추론용 키워드 사전 ──
FUNCTIONAL_KEYWORDS = {
    'gripper': 'gripper',
    'finger': 'gripper',
    'grip': 'gripper',
    'jaw': 'gripper',
    'clamp': 'gripper',
    'conveyor': 'conveyor',
    'belt': 'conveyor',
    'roller': 'conveyor',
    'pusher': 'pusher',
    'push': 'pusher',
    'cylinder': 'pusher',
    'piston': 'pusher',
    'pallet': 'pallet',
    'stopper': 'stopper',
    'stop': 'stopper',
    'block': 'stopper',
    'sensor': 'sensor',
    'proximity': 'sensor',
    'detect': 'sensor',
    'photo': 'sensor',
    'arm': 'robot_arm',
    'shoulder': 'robot_arm',
    'elbow': 'robot_arm',
    'wrist': 'robot_arm',
    'base': 'base',
    'mount': 'mount',
    'shaft': 'robot_arm',
    'joint': 'robot_arm',
    'scara': 'robot_arm',
    'guide': 'guide',
    'slide': 'slide',
    'tower': 'structure',
    'shelf': 'structure',
    'case': 'structure',
    'body': 'structure',
    'receiver': 'structure',
}


def _extract_keywords_from_name(name: str) -> List[str]:
    """이름에서 의미 있는 토큰 추출 (snake_case, camelCase, 숫자 구분)"""
    # CamelCase → 분리
    tokens = re.sub(r'([a-z])([A-Z])', r'\1_\2', name)
    # 숫자-문자 경계 분리
    tokens = re.sub(r'([a-zA-Z])(\d)', r'\1_\2', tokens)
    tokens = re.sub(r'(\d)([a-zA-Z])', r'\1_\2', tokens)
    # _로 분리 후 소문자 변환, 빈 문자열 제거
    parts = [t.lower().strip() for t in re.split(r'[_\-\s]+', tokens) if t.strip()]
    # 순수 숫자, 1-2글자 무의미 토큰 제거 (v1, v2 등은 유지)
    return [p for p in parts if len(p) > 1 or p in ('j', 'l', 'r', 'z')]


def _infer_functional_group(name: str) -> Optional[str]:
    """링크/조인트 이름에서 기능 그룹 추론"""
    name_lower = name.lower()
    for keyword, group in FUNCTIONAL_KEYWORDS.items():
        if keyword in name_lower:
            return group
    return None


def _determine_primary_axis(axis_xyz: List[float]) -> str:
    """축 벡터에서 주축 결정"""
    if not axis_xyz or len(axis_xyz) < 3:
        return 'unknown'
    abs_vals = [abs(v) for v in axis_xyz]
    max_idx = abs_vals.index(max(abs_vals))
    axes = ['x', 'y', 'z']
    return axes[max_idx]


def parse_urdf(urdf_content: str) -> Dict:
    """
    URDF XML을 파싱하여 시맨틱 정보를 추출.
    
    Returns:
        {
            'robot_name': str,
            'movable_joints': [...],
            'fixed_joints': [...],
            'links': [...],
            'sensors': [...],
            'conveyors': [...],
            'functional_groups': {...},
            'kinematic_chains': [...],
            'summary': {...}
        }
    """
    root = ET.fromstring(urdf_content)
    robot_name = root.attrib.get('name', 'unknown')

    # ── 링크 파싱 ──
    links = []
    link_map = {}
    for link_el in root.findall('.//link'):
        link_name = link_el.attrib.get('name', '')
        keywords = _extract_keywords_from_name(link_name)
        func_group = _infer_functional_group(link_name)

        has_visual = link_el.find('visual') is not None
        has_collision = link_el.find('collision') is not None

        # mesh 경로 추출
        mesh_path = None
        visual_el = link_el.find('visual/geometry/mesh')
        if visual_el is not None:
            mesh_path = visual_el.attrib.get('filename', '')

        # material 추출
        material = None
        mat_el = link_el.find('visual/material')
        if mat_el is not None:
            material = mat_el.attrib.get('name', '')

        link_info = {
            'name': link_name,
            'keywords': keywords,
            'functional_group': func_group,
            'has_visual': has_visual,
            'has_collision': has_collision,
            'mesh_path': mesh_path,
            'material': material,
        }
        links.append(link_info)
        link_map[link_name] = link_info

    # ── 조인트 파싱 ──
    movable_joints = []
    fixed_joints = []
    parent_child_map = {}  # child_link → joint

    for joint_el in root.findall('.//joint'):
        jname = joint_el.attrib.get('name', '')
        jtype = joint_el.attrib.get('type', 'fixed')

        # parent/child
        parent_el = joint_el.find('parent')
        child_el = joint_el.find('child')
        parent_link = parent_el.attrib.get('link', '') if parent_el is not None else ''
        child_link = child_el.attrib.get('link', '') if child_el is not None else ''

        # origin
        origin_el = joint_el.find('origin')
        origin_xyz = [0, 0, 0]
        origin_rpy = [0, 0, 0]
        if origin_el is not None:
            xyz_str = origin_el.attrib.get('xyz', '0 0 0')
            rpy_str = origin_el.attrib.get('rpy', '0 0 0')
            origin_xyz = [float(v) for v in xyz_str.split()]
            origin_rpy = [float(v) for v in rpy_str.split()]

        # axis
        axis_el = joint_el.find('axis')
        axis_xyz = [0, 0, 1]  # default Z
        if axis_el is not None:
            axis_str = axis_el.attrib.get('xyz', '0 0 1')
            axis_xyz = [float(v) for v in axis_str.split()]

        # limits
        limit_el = joint_el.find('limit')
        limits = None
        if limit_el is not None:
            limits = {
                'lower': float(limit_el.attrib.get('lower', 0)),
                'upper': float(limit_el.attrib.get('upper', 0)),
                'effort': float(limit_el.attrib.get('effort', 0)),
                'velocity': float(limit_el.attrib.get('velocity', 0)),
            }

        # 기능 추론 — child_link 우선 (더 구체적), 그 다음 parent, 마지막으로 joint 이름
        # 예: Slider_41의 child가 Gripper_Finger_L → gripper가 slide보다 우선
        SPECIFIC_GROUPS = {'gripper', 'robot_arm', 'conveyor', 'sensor', 'pusher', 'pallet', 'stopper'}
        func_group = _infer_functional_group(child_link)
        if not func_group or func_group not in SPECIFIC_GROUPS:
            parent_fg = _infer_functional_group(parent_link)
            if parent_fg and parent_fg in SPECIFIC_GROUPS:
                func_group = parent_fg
        if not func_group:
            func_group = _infer_functional_group(jname)
        if not func_group:
            func_group = _infer_functional_group(parent_link)

        primary_axis = _determine_primary_axis(axis_xyz)

        joint_info = {
            'name': jname,
            'type': jtype,
            'parent_link': parent_link,
            'child_link': child_link,
            'origin_xyz': origin_xyz,
            'origin_rpy': origin_rpy,
            'axis_xyz': axis_xyz,
            'primary_axis': primary_axis,
            'limits': limits,
            'functional_group': func_group,
            'keywords': _extract_keywords_from_name(jname),
        }

        parent_child_map[child_link] = joint_info

        if jtype in ('revolute', 'prismatic', 'continuous'):
            # 범위 정보 추가
            if limits:
                if jtype in ('revolute', 'continuous'):
                    range_deg = (limits['upper'] - limits['lower']) * 180 / math.pi
                    joint_info['range_degrees'] = round(range_deg, 2)
                    joint_info['unit'] = 'rad'
                else:  # prismatic
                    range_mm = (limits['upper'] - limits['lower']) * 1000
                    joint_info['range_mm'] = round(range_mm, 2)
                    joint_info['unit'] = 'm'
            movable_joints.append(joint_info)
        else:
            fixed_joints.append(joint_info)

    # ── 센서 링크 식별 ──
    sensors = []
    for link in links:
        if link['functional_group'] == 'sensor':
            # 센서와 연결된 조인트 찾기
            connected_joint = parent_child_map.get(link['name'])
            sensor_info = {
                'link_name': link['name'],
                'keywords': link['keywords'],
                'material': link['material'],
            }
            if connected_joint:
                sensor_info['parent_link'] = connected_joint.get('parent_link', '')
                sensor_info['position'] = connected_joint.get('origin_xyz', [0, 0, 0])
            sensors.append(sensor_info)

    # ── 컨베이어 링크 식별 ──
    conveyors = []
    for link in links:
        if link['functional_group'] == 'conveyor':
            connected_joint = parent_child_map.get(link['name'])
            conv_info = {
                'link_name': link['name'],
                'keywords': link['keywords'],
            }
            if connected_joint:
                conv_info['parent_link'] = connected_joint.get('parent_link', '')
                conv_info['position'] = connected_joint.get('origin_xyz', [0, 0, 0])
            conveyors.append(conv_info)

    # ── 기능 그룹별 분류 ──
    functional_groups = {}
    for j in movable_joints:
        grp = j.get('functional_group', 'unknown') or 'unknown'
        if grp not in functional_groups:
            functional_groups[grp] = []
        functional_groups[grp].append(j['name'])

    # ── 운동학적 체인 추출 ──
    kinematic_chains = _build_kinematic_chains(movable_joints, link_map)

    # ── 요약 ──
    summary = {
        'robot_name': robot_name,
        'total_links': len(links),
        'total_joints': len(movable_joints) + len(fixed_joints),
        'movable_joints': len(movable_joints),
        'revolute_joints': sum(1 for j in movable_joints if j['type'] == 'revolute'),
        'prismatic_joints': sum(1 for j in movable_joints if j['type'] == 'prismatic'),
        'continuous_joints': sum(1 for j in movable_joints if j['type'] == 'continuous'),
        'sensors': len(sensors),
        'conveyors': len(conveyors),
        'functional_groups': {k: len(v) for k, v in functional_groups.items()},
    }

    return {
        'robot_name': robot_name,
        'movable_joints': movable_joints,
        'fixed_joints': fixed_joints,
        'links': links,
        'sensors': sensors,
        'conveyors': conveyors,
        'functional_groups': functional_groups,
        'kinematic_chains': kinematic_chains,
        'summary': summary,
    }


def _build_kinematic_chains(movable_joints: List[Dict], link_map: Dict) -> List[Dict]:
    """연속된 movable joints를 운동학적 체인으로 묶기"""
    # child_link → joint 맵 구축
    child_to_joint = {j['child_link']: j for j in movable_joints}
    # parent_link → joint 맵 구축
    parent_to_joints = {}
    for j in movable_joints:
        pl = j['parent_link']
        if pl not in parent_to_joints:
            parent_to_joints[pl] = []
        parent_to_joints[pl].append(j)

    visited = set()
    chains = []

    for j in movable_joints:
        if j['name'] in visited:
            continue
        # 체인의 루트 찾기 (parent가 movable joint의 child이 아닌 경우)
        current = j
        while current['parent_link'] in child_to_joint:
            current = child_to_joint[current['parent_link']]
        
        # 루트부터 체인 순회
        chain = []
        queue = [current]
        while queue:
            node = queue.pop(0)
            if node['name'] in visited:
                continue
            visited.add(node['name'])
            chain.append(node['name'])
            # child_link에서 시작하는 다음 조인트 찾기
            next_joints = parent_to_joints.get(node['child_link'], [])
            queue.extend(next_joints)

        if len(chain) > 1:
            # 체인의 기능 추론
            func_groups = set()
            for jname in chain:
                jobj = next((jj for jj in movable_joints if jj['name'] == jname), None)
                if jobj and jobj.get('functional_group'):
                    func_groups.add(jobj['functional_group'])

            chains.append({
                'joints': chain,
                'length': len(chain),
                'functional_groups': list(func_groups),
            })

    return chains


def parse_urdf_file(filepath: str) -> Dict:
    """파일 경로에서 URDF를 읽어 파싱"""
    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()
    return parse_urdf(content)


# ── CLI 테스트 ──
if __name__ == '__main__':
    import json
    import sys

    if len(sys.argv) < 2:
        print("Usage: python urdf_parser.py <urdf_file>")
        sys.exit(1)

    result = parse_urdf_file(sys.argv[1])

    print("=== URDF Analysis ===")
    print(f"Robot: {result['robot_name']}")
    print(f"\n--- Summary ---")
    for k, v in result['summary'].items():
        print(f"  {k}: {v}")

    print(f"\n--- Movable Joints ({len(result['movable_joints'])}) ---")
    for j in result['movable_joints']:
        lim = j.get('limits', {})
        extra = ''
        if j['type'] in ('revolute', 'continuous'):
            extra = f" range={j.get('range_degrees', '?')}°"
        else:
            extra = f" range={j.get('range_mm', '?')}mm"
        print(f"  {j['name']:25s} type={j['type']:12s} axis={j['primary_axis']} "
              f"func={j.get('functional_group', '-'):12s}{extra}")
        print(f"    parent={j['parent_link']} → child={j['child_link']}")

    if result['sensors']:
        print(f"\n--- Sensors ({len(result['sensors'])}) ---")
        for s in result['sensors']:
            print(f"  {s['link_name']} parent={s.get('parent_link', '?')} pos={s.get('position', '?')}")

    if result['conveyors']:
        print(f"\n--- Conveyors ({len(result['conveyors'])}) ---")
        for c in result['conveyors']:
            print(f"  {c['link_name']}")

    if result['kinematic_chains']:
        print(f"\n--- Kinematic Chains ---")
        for ch in result['kinematic_chains']:
            print(f"  Chain ({ch['length']}): {' → '.join(ch['joints'])} groups={ch['functional_groups']}")
