"""
SCL 트랜스파일러 + PLCopen XML 변환 통합 테스트

1. 트랜스파일러 단독 테스트 (Siemens 문법 변환 확인)
2. 트랜스파일러 + XML 변환 통합 테스트
3. 수집된 실제 코드에 적용 + XSD 검증
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'backend'))

import glob
from lxml import etree
from scl_transpiler import SCLTranspiler
from xml_generator import convert_scl_to_plcopen

print("=" * 70)
print("1. 트랜스파일러 단독 테스트")
print("=" * 70)

transpiler = SCLTranspiler()

# 테스트 케이스: Siemens 전용 문법이 포함된 본문 코드
test_body = '''
    // Siemens SCL 본문 코드 예시
    #tempResult := 0;
    #counter := #counter + 1;
    
    IF #bEnable THEN
        "DB_Motor".speed := #targetSpeed;
        "DB_Motor".direction := 1;
        "DB_Config".maxSpeed := 1500;
    END_IF;
    
    REGION Safety Check
        IF "DB_Safety".eStop THEN
            #tempResult := -1;
        END_IF;
    END_REGION
    
    // 타입 캐스트
    #realValue := INT_TO_REAL(#nCount);
    #byteVal := BOOL_TO_BYTE(#bFlag);
    
    // S7 함수
    RD_SYS_T(#dtCurrent);
    #cycleTime := RUNTIME(#rtTimer);
    
    // ENO 체크
    IF ENO THEN
        #bSuccess := TRUE;
    END_IF;
    
    // 직접 주소
    bSensor := %I0.0;
    bValve := %Q0.1;
'''

result = transpiler.transpile(test_body)

print("\n--- 변환 전 (일부) ---")
for line in test_body.strip().split('\n')[:10]:
    print(f"  {line}")
print("  ...")

print("\n--- 변환 후 (일부) ---")
for line in result.code.strip().split('\n')[:10]:
    print(f"  {line}")
print("  ...")

print(f"\n--- 변경 로그 ({len(result.changes)}건) ---")
for c in result.changes:
    print(f"  ✓ {c}")

print(f"\n--- 경고 ({len(result.warnings)}건) ---")
for w in result.warnings:
    print(f"  ⚠ {w}")

print(f"\n--- 통계 ---")
for k, v in result.stats.items():
    if v > 0:
        print(f"  {k}: {v}")


# =====================================================================
print(f"\n{'=' * 70}")
print("2. 트랜스파일러 + XML 변환 통합 테스트")
print("=" * 70)

# Siemens SCL 전체 코드 (선언부 + 본문)
test_scl_full = '''
FUNCTION_BLOCK FB_MotorControl
VAR_INPUT
    bStart : BOOL;
    nTargetSpeed : INT;
END_VAR
VAR_OUTPUT
    bRunning : BOOL;
    rActualSpeed : REAL;
END_VAR
VAR
    tonDelay : TON;
    nState : INT := 0;
END_VAR
BEGIN
    IF #bStart THEN
        #nState := 1;
        #bRunning := TRUE;
        #rActualSpeed := INT_TO_REAL(#nTargetSpeed) * 0.95;
    ELSE
        #nState := 0;
        #bRunning := FALSE;
        #rActualSpeed := 0.0;
    END_IF;
    
    IF ENO THEN
        "DB_Log".lastSpeed := #rActualSpeed;
    END_IF;
END_FUNCTION_BLOCK
'''

# transpile_body=False (기존 동작)
result_no_transpile = convert_scl_to_plcopen(test_scl_full, transpile_body=False)
# transpile_body=True (새 기능)
result_with_transpile = convert_scl_to_plcopen(test_scl_full, transpile_body=True)

print("\n--- transpile_body=False (본문에 #변수 등 남아있음) ---")
xml1 = result_no_transpile['xml']
# body 부분 추출
import re
body_match = re.search(r'<xhtml:xhtml>(.*?)</xhtml:xhtml>', xml1, re.DOTALL)
if body_match:
    body_text = body_match.group(1).strip()
    for line in body_text.split('\n')[:5]:
        print(f"  {line}")

print("\n--- transpile_body=True (IEC ST로 변환됨) ---")
xml2 = result_with_transpile['xml']
body_match = re.search(r'<xhtml:xhtml>(.*?)</xhtml:xhtml>', xml2, re.DOTALL)
if body_match:
    body_text = body_match.group(1).strip()
    for line in body_text.split('\n')[:5]:
        print(f"  {line}")

print(f"\n변경 로그: {result_with_transpile['transpile_changes']}")
print(f"경고: {result_with_transpile['transpile_warnings']}")


# =====================================================================
print(f"\n{'=' * 70}")
print("3. 수집된 코드 전체 — 트랜스파일러 + XSD 검증")
print("=" * 70)

# XSD 로드
xsd_path = os.path.join(os.path.dirname(__file__), 'tc6_xml_v201.xsd')
with open(xsd_path, 'rb') as f:
    xsd_doc = etree.parse(f)
schema = etree.XMLSchema(xsd_doc)

# 파일 수집
collected_dir = os.path.join(os.path.dirname(__file__), 'collected_plc_codes')
test_dir = os.path.join(os.path.dirname(__file__), 'test_scl')
files = []
for ext in ['*.scl', '*.st']:
    files.extend(glob.glob(os.path.join(collected_dir, '**', ext), recursive=True))
    files.extend(glob.glob(os.path.join(test_dir, ext)))

stats = {'pass': 0, 'fail': 0, 'skip': 0}
total_changes = 0
total_warnings = 0

for fpath in sorted(files):
    with open(fpath, 'r', encoding='utf-8', errors='ignore') as f:
        code = f.read()
    
    if len(code.strip().splitlines()) < 5:
        stats['skip'] += 1
        continue
    
    result = convert_scl_to_plcopen(code, transpile_body=True)
    
    if not result['xml'].strip():
        stats['skip'] += 1
        continue
    
    total_changes += len(result.get('transpile_changes', []))
    total_warnings += len(result.get('transpile_warnings', []))
    
    try:
        xml_doc = etree.fromstring(result['xml'].encode('utf-8'))
        is_valid = schema.validate(xml_doc)
        if is_valid:
            stats['pass'] += 1
        else:
            stats['fail'] += 1
            print(f"  [FAIL] {os.path.relpath(fpath)}")
            for e in schema.error_log:
                print(f"    {e.message[:100]}")
    except Exception as e:
        stats['fail'] += 1
        print(f"  [ERROR] {os.path.relpath(fpath)}: {e}")

tested = stats['pass'] + stats['fail']
print(f"\nResults:")
print(f"  PASS (XSD valid):    {stats['pass']}")
print(f"  FAIL (XSD invalid):  {stats['fail']}")
print(f"  SKIP:                {stats['skip']}")
if tested > 0:
    print(f"  XSD Validation:      {stats['pass']/tested*100:.1f}% ({stats['pass']}/{tested})")
print(f"\n  Total transpile changes:  {total_changes}")
print(f"  Total transpile warnings: {total_warnings}")
print(f"{'=' * 70}")
