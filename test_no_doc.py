"""DOC 주석 제거 후 Tier B 시맨틱 매칭 검증 테스트"""
import re
import tempfile
import os
import requests

BASE = 'http://localhost:8001'
plc_file = r'C:\Users\yang0\Downloads\Unity-Robotics-Hub-main\INP3\scl_to_plcopen\codesys_test\FB_ScaraPickPlace_transpiled.xml'
urdf_file = r'C:\Users\yang0\Downloads\Unity-Robotics-Hub-main\INP3\INP3\INP3.urdf'

# ── XML에서 <documentation>...</documentation> 블록 전부 제거 ──
with open(plc_file, 'r', encoding='utf-8') as f:
    xml_content = f.read()

# 멀티라인으로 <documentation>...</documentation> 제거
stripped = re.sub(
    r'\s*<documentation>.*?</documentation>',
    '',
    xml_content,
    flags=re.DOTALL
)

doc_count = len(re.findall(r'<documentation>', xml_content))
print(f'원본 DOC 주석 수: {doc_count}')
print(f'제거 후 DOC 주석 수: {len(re.findall(r"<documentation>", stripped))}')

# 임시 파일로 저장
tmp_dir = tempfile.mkdtemp()
tmp_xml = os.path.join(tmp_dir, 'FB_ScaraPickPlace_no_doc.xml')
with open(tmp_xml, 'w', encoding='utf-8') as f:
    f.write(stripped)

# ── API 호출 ──
print('\n' + '='*60)
print(' TEST: DOC 주석 없이 Tier B 시맨틱 매칭 검증')
print('='*60)

with open(tmp_xml, 'rb') as pf, open(urdf_file, 'rb') as uf:
    files = {
        'plcopen_file': ('FB_ScaraPickPlace_no_doc.xml', pf, 'application/xml'),
        'urdf_file': ('INP3.urdf', uf, 'application/xml'),
    }
    resp = requests.post(f'{BASE}/api/generate-mapping', files=files)

data = resp.json()
print('Status:', resp.status_code)

if resp.status_code == 200:
    mappings = data['mapping']['mappings']
    summary = data['mapping']['summary']

    print(f'\n총 매핑: {summary["total_mappings"]}')
    print(f'Tier A: {summary["tier_a_count"]}, Tier B: {summary["tier_b_count"]}, Tier C: {summary["tier_c_count"]}')
    print(f'높은 신뢰도: {summary["high_confidence"]}, 중간: {summary["medium_confidence"]}, 낮음: {summary["low_confidence"]}')

    print(f'\n{"Tier":<10} {"PLC 변수":<25} {"→":<3} {"URDF 대상":<25} {"신뢰도":<8} 근거')
    print('-'*100)
    for m in mappings:
        target = m.get('urdf_joint') or m.get('urdf_sensor', '')
        paired = m.get('urdf_joint_paired', '')
        paired_str = f' (+{paired})' if paired else ''
        print(f'{m["tier"]:<10} {m["plc_var_name"]:<25} →  {target + paired_str:<25} {m["confidence"]:<8.3f} {m["reason"]}')

    # ── 검증 ──
    print('\n' + '='*60)
    print(' 검증 결과')
    print('='*60)

    results = {}
    for m in mappings:
        results[m['plc_var_name']] = m.get('urdf_joint') or m.get('urdf_sensor', '')

    checks = [
        ('bStopper_L_Sol', 'Slider_17', 'stopper→pallet(Slider_17)'),
        ('bStopper_L_Open', 'Slider_17', 'Open→Sol과 같은 대상'),
        ('bStopper_L_Close', 'Slider_17', 'Close→Sol과 같은 대상'),
        ('bSensor_Entry', 'InP_Sensor_11', 'Entry→Sensor_11(최소X)'),
        ('bSensor_Middle', 'InP_Sensor_21', 'Middle→Sensor_21'),
        ('bSensor_Exit', 'InP_Sensor_31', 'Exit→Sensor_31(최대X)'),
        ('bConveyor_Run', 'InP_Conveyor_v21', '컨베이어 매칭'),
    ]

    all_pass = True
    for plc_var, expected, desc in checks:
        actual = results.get(plc_var, '(미매핑)')
        ok = actual == expected
        status = '✅ PASS' if ok else '❌ FAIL'
        if not ok:
            all_pass = False
        print(f'  {status}  {plc_var:<25} → {actual:<25} (기대: {expected}) — {desc}')

    no_tier_a = all(m['tier'] != 'A' for m in mappings)
    print(f'\n  {"✅" if no_tier_a else "❌"}  Tier A 매핑 없음 (DOC 제거 확인): {"PASS" if no_tier_a else "FAIL — Tier A가 존재합니다!"}')

    print(f'\n{"="*60}')
    if all_pass and no_tier_a:
        print(' 🎉 모든 검증 통과! DOC 없이도 Tier B 시맨틱 매칭 정상 동작')
    else:
        print(' ⚠️ 일부 검증 실패 — 확인 필요')
    print('='*60)
else:
    import json
    print('Error:', json.dumps(data, indent=2, ensure_ascii=False))

# 정리
os.remove(tmp_xml)
os.rmdir(tmp_dir)
