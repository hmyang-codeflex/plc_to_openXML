"""매핑 엔진 통합 테스트 (v2.0)"""
import requests
import json

BASE = 'http://localhost:8001'
plc_file = r'C:\Users\yang0\Downloads\Unity-Robotics-Hub-main\INP3\scl_to_plcopen\codesys_test\FB_ScaraPickPlace_transpiled.xml'
urdf_file = r'C:\Users\yang0\Downloads\Unity-Robotics-Hub-main\INP3\INP3\INP3.urdf'

# ── Test 1: Single-FB 매핑 ──
print('='*60)
print(' TEST 1: Single-FB Enhanced Mapping')
print('='*60)

with open(plc_file, 'rb') as pf, open(urdf_file, 'rb') as uf:
    files = {
        'plcopen_file': ('FB_ScaraPickPlace.xml', pf, 'application/xml'),
        'urdf_file': ('INP3.urdf', uf, 'application/xml'),
    }
    resp = requests.post(f'{BASE}/api/generate-mapping', files=files)

data = resp.json()
print('Status:', resp.status_code)

if resp.status_code == 200:
    print('\n=== Mapping Summary ===')
    ms = data['mapping']['summary']
    for k, v in ms.items():
        print(f'  {k}: {v}')

    mappings = data['mapping']['mappings']
    print(f'\n=== Mappings ({len(mappings)}) ===')
    for m in mappings:
        target = m.get('urdf_joint') or m.get('urdf_sensor', '')
        paired = m.get('urdf_joint_paired', '')
        paired_str = f' (+{paired})' if paired else ''
        print(f'  [{m["tier"]}] {m["plc_var_name"]:30s} -> {target:25s}{paired_str} conf={m["confidence"]:.3f}')
        print(f'       reason: {m["reason"]}')

    unmapped_plc = data['mapping']['unmapped_plc']
    if unmapped_plc:
        print(f'\n=== Unmapped PLC ({len(unmapped_plc)}) ===')
        for u in unmapped_plc:
            np_flag = ' [non-physical]' if u.get('non_physical') else ''
            print(f'  {u["name"]} ({u["category"]}){np_flag}')

    unmapped_urdf = data['mapping']['unmapped_urdf']
    if unmapped_urdf:
        print(f'\n=== Unmapped URDF ({len(unmapped_urdf)}) ===')
        for u in unmapped_urdf:
            print(f'  {u["name"]} ({u.get("type", "")})')

    print('\n=== Config JSON Preview ===')
    cfg = data['config_json']
    print(f'  device: {cfg["display_name"]}')
    print(f'  axes: {len(cfg["joints"]["axes"])}')
    for ax in cfg['joints']['axes']:
        paired_info = f' (paired: {ax["paired_joint"]})' if ax.get('paired_joint') else ''
        print(f'    {ax["id"]:20s} plc={ax["plc_variable"]:25s} conf={ax["confidence"]:.3f}{paired_info}')
    if cfg.get('sensors'):
        print(f'  sensors: {len(cfg["sensors"])}')
        for s in cfg['sensors']:
            print(f'    {s["id"]:20s} plc={s["plc_variable"]:25s} conf={s["confidence"]:.3f}')
else:
    print('Error:', json.dumps(data, indent=2, ensure_ascii=False))

# ── Test 2: Multi-FB 매핑 ──
print('\n' + '='*60)
print(' TEST 2: Multi-FB Integrated Mapping')
print('='*60)

import os
codesys_dir = r'C:\Users\yang0\Downloads\Unity-Robotics-Hub-main\INP3\scl_to_plcopen\codesys_test'
xml_files = [f for f in os.listdir(codesys_dir) if f.endswith('.xml')][:3]  # 최대 3파일

if len(xml_files) >= 2:
    file_handles = []
    files_data = []
    for fname in xml_files:
        fh = open(os.path.join(codesys_dir, fname), 'rb')
        file_handles.append(fh)
        files_data.append(('plcopen_files', (fname, fh, 'application/xml')))

    with open(urdf_file, 'rb') as uf:
        files_data.append(('urdf_file', ('INP3.urdf', uf, 'application/xml')))
        resp2 = requests.post(f'{BASE}/api/generate-mapping-multi', files=files_data)

    for fh in file_handles:
        fh.close()

    data2 = resp2.json()
    print('Status:', resp2.status_code)

    if resp2.status_code == 200:
        print(f'Multi-FB: {data2.get("multi_fb", False)}')
        ms2 = data2['mapping']['summary']
        print(f'\n=== Summary ===')
        print(f'  FB count: {ms2.get("fb_count", "?")}')
        print(f'  FB names: {ms2.get("fb_names", [])}')
        print(f'  Total mappings: {ms2["total_mappings"]}')
        print(f'  Tier A: {ms2["tier_a_count"]}, B: {ms2["tier_b_count"]}, C: {ms2["tier_c_count"]}')
        print(f'  Paired joints: {ms2.get("paired_joints", {})}')

        fb_sum = ms2.get('fb_mapping_summary', {})
        if fb_sum:
            print(f'\n=== FB-level Summary ===')
            for fb, stats in fb_sum.items():
                print(f'  {fb}: {stats["count"]} mappings (H:{stats["high"]}, M:{stats["medium"]}, L:{stats["low"]})')

        print(f'\n=== All Mappings ({ms2["total_mappings"]}) ===')
        for m in data2['mapping']['mappings']:
            target = m.get('urdf_joint') or m.get('urdf_sensor', '')
            paired = m.get('urdf_joint_paired', '')
            paired_str = f' (+{paired})' if paired else ''
            pou = m.get('plc_pou', '')
            print(f'  [{m["tier"]}] {pou}::{m["plc_var_name"]:25s} -> {target:25s}{paired_str} conf={m["confidence"]:.3f}')
    else:
        print('Error:', json.dumps(data2, indent=2, ensure_ascii=False))
else:
    print(f'Not enough XML files in {codesys_dir}: found {len(xml_files)}')

# ── Test 3: Save-Mapping (수동 편집 저장) ──
print('\n' + '='*60)
print(' TEST 3: Save-Mapping (Manual Edit)')
print('='*60)

save_body = {
    'mappings': [
        {
            'plc_var_name': 'bStopper_L_Sol',
            'plc_var_type': 'BOOL',
            'urdf_joint': 'Slider_17',
            'urdf_joint_type': 'prismatic',
            'tier': 'A',
            'confidence': 0.95,
            'status': 'approved',
        },
        {
            'plc_var_name': 'bConveyor_Run',
            'plc_var_type': 'BOOL',
            'urdf_joint': 'InP_Conveyor_v21',
            'urdf_joint_type': 'conveyor_link',
            'tier': 'B',
            'confidence': 0.75,
            'status': 'approved',
            'manually_edited': False,
        },
        {
            'plc_var_name': 'bSensor_Entry',
            'plc_var_type': 'BOOL',
            'urdf_sensor': 'InP_Sensor_11',
            'tier': 'A',
            'confidence': 0.95,
            'status': 'rejected',
        },
        {
            'plc_var_name': 'manual_test_var',
            'plc_var_type': 'REAL',
            'urdf_joint': 'Rotation_31',
            'urdf_joint_type': 'revolute',
            'tier': 'M',
            'confidence': 1.0,
            'status': 'approved',
            'manually_edited': True,
        },
    ],
    'urdf_summary': {'robot_name': 'INP3_TestBot'},
}

resp3 = requests.post(f'{BASE}/api/save-mapping', json=save_body)
print(f'Status: {resp3.status_code}')
if resp3.status_code == 200:
    d3 = resp3.json()
    print(f'  Result: {d3["status"]}')
    print(f'  Approved: {d3["approved_count"]}, Rejected: {d3["rejected_count"]}')
    cfg3 = d3['config_json']
    print(f'  Config axes: {len(cfg3["joints"]["axes"])}')
    for ax in cfg3['joints']['axes']:
        me = ' [manual]' if ax.get('manually_edited') else ''
        print(f'    {ax["id"]:20s} plc={ax["plc_variable"]:25s} tier={ax["mapping_tier"]}{me}')
    print(f'  Config sensors: {len(cfg3["sensors"])}')
    for s in cfg3['sensors']:
        print(f'    {s["id"]:20s} plc={s["plc_variable"]:25s}')
else:
    print('Error:', resp3.text)

# ── Test 4: URDF Parse (standalone) ──
print('\n' + '='*60)
print(' TEST 4: URDF Parse Standalone')
print('='*60)

with open(urdf_file, 'rb') as uf:
    resp4 = requests.post(f'{BASE}/api/parse-urdf', files={'file': ('INP3.urdf', uf, 'application/xml')})

if resp4.status_code == 200:
    d4 = resp4.json()
    print(f'  Robot: {d4["robot_name"]}')
    print(f'  Movable joints: {d4["summary"]["movable_joints"]}')
    print(f'  Sensors: {d4["summary"]["sensors"]}')
    print(f'  Conveyors: {d4["summary"]["conveyors"]}')
    print(f'  Kinematic chains: {len(d4.get("kinematic_chains", []))}')
    for j in d4['movable_joints']:
        print(f'    {j["name"]:20s} type={j["type"]:12s} fg={j.get("functional_group",""):12s} axis={j.get("primary_axis","")}')
else:
    print('Error:', resp4.text)

# ── Summary ──
print('\n' + '='*60)
print(' ALL TESTS COMPLETE')
print('='*60)
