"""워크셀 용접 SCL 변환 테스트"""
import sys, os
sys.path.insert(0, os.path.join('.', 'backend'))
from scl_parser import SCLParser
from xml_generator import convert_scl_to_plcopen

with open('test_scl/workcell_welding.scl', 'r', encoding='utf-8') as f:
    scl = f.read()

scl_lines = len(scl.split('\n'))
print(f'SCL: {scl_lines} lines')

# 파싱
parser = SCLParser()
result = parser.parse(scl)

print(f'POU: {len(result.pous)}')
for p in result.pous:
    total_v = sum(len(vb.variables) for vb in p.var_blocks)
    blocks = {vb.block_type: len(vb.variables) for vb in p.var_blocks}
    body_lines = len(p.body_code.split('\n')) if p.body_code else 0
    ret = p.return_type if p.return_type else "-"
    print(f'  [{p.pou_type}] {p.name} / vars={total_v} {blocks} / body={body_lines}lines / ret={ret}')

print(f'TYPE: {len(result.user_types)}')
for ut in result.user_types:
    if ut.type_kind == 'STRUCT':
        print(f'  [STRUCT] {ut.name} / members={len(ut.members)}')
    elif ut.type_kind == 'ENUM':
        print(f'  [ENUM] {ut.name} / values={len(ut.enum_values)}')

print(f'DATA_BLOCK: {len(result.data_blocks)}')
print(f'Warnings: {result.warnings}')
print(f'Errors: {result.errors}')

# XML 변환
conv = convert_scl_to_plcopen(scl)
xml = conv['xml']
xml_lines = len(xml.split('\n'))
print(f'\nXML: {xml_lines} lines')
print(f'XML valid: {xml.startswith("<?xml")}')
print(f'Convert errors: {conv["errors"]}')

# XML 파일 저장
with open('test_scl/workcell_welding_output.xml', 'w', encoding='utf-8') as f:
    f.write(xml)
print('\nSaved: workcell_welding_output.xml')
