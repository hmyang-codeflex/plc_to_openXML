"""
FastAPI Backend — SCL → PLCopen XML 변환 API 서버
"""

import sys
import os
from pathlib import Path
from typing import Dict, List
from fastapi import FastAPI, UploadFile, File, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

# backend 모듈 경로 추가
sys.path.insert(0, str(Path(__file__).parent))

from scl_parser import SCLParser
from xml_generator import convert_scl_to_plcopen
from plcopen_var_extractor import analyze_plcopen_for_mapping
from urdf_parser import parse_urdf
from mapping_engine import generate_mapping, generate_mapping_multi, export_config_json

app = FastAPI(
    title="SCL to PLCopen XML Converter",
    description="Siemens SCL → PLCopen XML TC6 v2.01 변환 API",
    version="1.0.0"
)


def convert_sets(obj):
    """set → list 변환 (JSON 직렬화용)"""
    if isinstance(obj, set):
        return sorted(list(obj))
    if isinstance(obj, dict):
        return {k: convert_sets(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [convert_sets(i) for i in obj]
    return obj

# CORS 설정 (React 개발 서버 허용)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://localhost:5174", "http://localhost:5175"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {"message": "SCL to PLCopen XML Converter API", "version": "1.0.0"}


@app.post("/api/convert")
async def convert_scl(
    file: UploadFile = File(None),
    code: str = Form(None),
    company_name: str = Form(""),
    product_name: str = Form("SCL_Project"),
    product_version: str = Form("1.0"),
    transpile_body: bool = Form(False)
):
    """
    SCL 코드를 PLCopen XML로 변환

    - file: .scl 파일 업로드
    - code: 직접 코드 텍스트 입력
    - company_name: 회사명 (fileHeader용)
    - product_name: 프로젝트명
    - product_version: 버전
    """
    # 입력 소스 결정
    scl_code = ""
    filename = ""

    if file:
        content = await file.read()
        scl_code = content.decode("utf-8", errors="replace")
        filename = file.filename or "uploaded.scl"
    elif code:
        scl_code = code
        filename = "direct_input.scl"
    else:
        return JSONResponse(
            status_code=400,
            content={"error": "파일 또는 코드를 입력해주세요"}
        )

    # 변환 실행
    result = convert_scl_to_plcopen(
        scl_code=scl_code,
        company_name=company_name,
        product_name=product_name,
        product_version=product_version,
        transpile_body=transpile_body
    )

    return {
        "filename": filename,
        "xml": result["xml"],
        "parse_result": result["parse_result"],
        "warnings": result["warnings"],
        "errors": result["errors"],
        "transpile_changes": result.get("transpile_changes", []),
        "transpile_warnings": result.get("transpile_warnings", [])
    }


@app.post("/api/parse")
async def parse_only(
    file: UploadFile = File(None),
    code: str = Form(None)
):
    """SCL 코드를 파싱만 수행 (XML 생성 없이 구조 분석)"""
    scl_code = ""
    if file:
        content = await file.read()
        scl_code = content.decode("utf-8", errors="replace")
    elif code:
        scl_code = code
    else:
        return JSONResponse(
            status_code=400,
            content={"error": "파일 또는 코드를 입력해주세요"}
        )

    parser = SCLParser()
    result = parser.parse(scl_code)

    # 구조화된 결과 반환
    pous_info = []
    for pou in result.pous:
        var_summary = {}
        for vb in pou.var_blocks:
            var_summary[vb.block_type] = [
                {
                    "name": v.name,
                    "type": v.data_type,
                    "comment": v.comment,
                    "initial_value": v.initial_value,
                    "address": v.address
                }
                for v in vb.variables
            ]

        pous_info.append({
            "name": pou.name,
            "type": pou.pou_type,
            "variables": var_summary,
            "body_lines": len(pou.body_code.split('\n')) if pou.body_code else 0,
            "body_preview": pou.body_code[:300] + "..." if len(pou.body_code) > 300 else pou.body_code
        })

    return {
        "pous": pous_info,
        "user_types": [
            {
                "name": ut.name,
                "kind": ut.type_kind,
                "members": [{"name": m.name, "type": m.data_type, "comment": m.comment}
                            for m in ut.members] if ut.members else [],
                "enum_values": ut.enum_values,
                "base_type": ut.base_type
            }
            for ut in result.user_types
        ],
        "data_blocks": [
            {
                "name": db.name,
                "fb_type": db.fb_type,
                "variables": [{"name": v.name, "type": v.data_type, "comment": v.comment,
                               "initial_value": v.initial_value}
                              for v in db.variables]
            }
            for db in result.data_blocks
        ],
        "warnings": result.warnings,
        "errors": result.errors
    }


@app.post("/api/download-xml")
async def download_xml(
    file: UploadFile = File(None),
    code: str = Form(None),
    company_name: str = Form(""),
    product_name: str = Form("SCL_Project"),
    product_version: str = Form("1.0")
):
    """PLCopen XML 파일로 다운로드"""
    scl_code = ""
    if file:
        content = await file.read()
        scl_code = content.decode("utf-8", errors="replace")
    elif code:
        scl_code = code
    else:
        return JSONResponse(
            status_code=400,
            content={"error": "파일 또는 코드를 입력해주세요"}
        )

    result = convert_scl_to_plcopen(
        scl_code=scl_code,
        company_name=company_name,
        product_name=product_name,
        product_version=product_version
    )

    if result["errors"]:
        return JSONResponse(
            status_code=422,
            content={"errors": result["errors"]}
        )

    return Response(
        content=result["xml"],
        media_type="application/xml",
        headers={
            "Content-Disposition": f'attachment; filename="{product_name}.xml"'
        }
    )


@app.post("/api/analyze-mapping")
async def analyze_mapping(file: UploadFile = File(...)):
    """PLCopen XML 파일에서 변수 추출 및 매핑 분석"""
    content = await file.read()
    xml_content = content.decode("utf-8", errors="replace")
    filename = file.filename or "uploaded.xml"

    try:
        analysis = analyze_plcopen_for_mapping(xml_content=xml_content, filename=filename)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"XML 분석 실패: {str(e)}"}
        )

    # set → list 변환 (JSON 직렬화)
    return convert_sets(analysis)


@app.post("/api/parse-urdf")
async def parse_urdf_endpoint(file: UploadFile = File(...)):
    """URDF 파일을 파싱하여 조인트/센서 정보 추출"""
    content = await file.read()
    urdf_content = content.decode("utf-8", errors="replace")

    try:
        result = parse_urdf(urdf_content)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"URDF 파싱 실패: {str(e)}"}
        )

    return result


@app.post("/api/generate-mapping")
async def generate_mapping_endpoint(
    plcopen_file: UploadFile = File(...),
    urdf_file: UploadFile = File(...),
    skip_doc: str = Form("false")
):
    """PLCopen XML + URDF를 받아 자동 매핑 생성"""
    plc_content = await plcopen_file.read()
    urdf_content = await urdf_file.read()

    plc_xml = plc_content.decode("utf-8", errors="replace")
    urdf_xml = urdf_content.decode("utf-8", errors="replace")

    try:
        plc_analysis = analyze_plcopen_for_mapping(xml_content=plc_xml, filename=plcopen_file.filename or "plc.xml")
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"PLCopen XML 분석 실패: {str(e)}"}
        )

    try:
        urdf_analysis = parse_urdf(urdf_xml)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"URDF 파싱 실패: {str(e)}"}
        )

    try:
        skip = skip_doc.lower() in ('true', '1', 'yes')
        mapping_result = generate_mapping(convert_sets(plc_analysis), urdf_analysis, skip_doc=skip)
        config_json = export_config_json(mapping_result, urdf_analysis)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"매핑 생성 실패: {str(e)}"}
        )

    return convert_sets({
        'plc_file': plcopen_file.filename,
        'urdf_file': urdf_file.filename,
        'plc_summary': plc_analysis.get('summary', {}),
        'urdf_summary': urdf_analysis.get('summary', {}),
        'mapping': mapping_result,
        'config_json': config_json,
    })


@app.post("/api/generate-mapping-multi")
async def generate_mapping_multi_endpoint(
    plcopen_files: List[UploadFile] = File(...),
    urdf_file: UploadFile = File(...),
    skip_doc: str = Form("false")
):
    """여러 PLCopen XML 파일 + URDF를 받아 통합 매핑 생성"""
    urdf_content = await urdf_file.read()
    urdf_xml = urdf_content.decode("utf-8", errors="replace")

    try:
        urdf_analysis = parse_urdf(urdf_xml)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"URDF 파싱 실패: {str(e)}"}
        )

    plc_analyses = []
    plc_filenames = []
    for plc_file in plcopen_files:
        plc_content = await plc_file.read()
        plc_xml = plc_content.decode("utf-8", errors="replace")
        plc_filenames.append(plc_file.filename or "unknown.xml")
        try:
            analysis = analyze_plcopen_for_mapping(xml_content=plc_xml, filename=plc_file.filename or "plc.xml")
            plc_analyses.append(convert_sets(analysis))
        except Exception as e:
            return JSONResponse(
                status_code=422,
                content={"error": f"PLCopen XML 분석 실패 ({plc_file.filename}): {str(e)}"}
            )

    try:
        skip = skip_doc.lower() in ('true', '1', 'yes')
        mapping_result = generate_mapping_multi(plc_analyses, urdf_analysis, skip_doc=skip)
        config_json = export_config_json(mapping_result, urdf_analysis)
    except Exception as e:
        return JSONResponse(
            status_code=422,
            content={"error": f"통합 매핑 생성 실패: {str(e)}"}
        )

    # 통합 요약 생성
    merged_summary = {
        'total_variables': sum(a.get('summary', {}).get('total_variables', 0) for a in plc_analyses),
        'mappable_outputs_count': sum(a.get('summary', {}).get('mappable_outputs_count', 0) for a in plc_analyses),
        'mappable_inputs_count': sum(a.get('summary', {}).get('mappable_inputs_count', 0) for a in plc_analyses),
    }

    return convert_sets({
        'plc_files': plc_filenames,
        'urdf_file': urdf_file.filename,
        'plc_summary': merged_summary,
        'urdf_summary': urdf_analysis.get('summary', {}),
        'mapping': mapping_result,
        'config_json': config_json,
        'multi_fb': True,
    })


@app.post("/api/save-mapping")
async def save_mapping_endpoint(request: Request):
    """수동 매핑 수정 사항 저장 및 config.json 재생성"""
    body = await request.json()

    edited_mappings = body.get('mappings', [])
    urdf_summary = body.get('urdf_summary', {})

    # 매핑 결과 재구성
    approved = [m for m in edited_mappings if m.get('status') != 'rejected']
    rejected = [m for m in edited_mappings if m.get('status') == 'rejected']

    # config.json 재생성
    config = {
        'device_id': 'manual_mapped',
        'device_type': 'manual_edited',
        'display_name': urdf_summary.get('robot_name', 'Unknown Robot'),
        'joints': {'axes': []},
        'sensors': [],
    }

    for m in approved:
        if m.get('urdf_joint'):
            axis_entry = {
                'id': m['urdf_joint'],
                'type': m.get('urdf_joint_type', ''),
                'display_name': f"{m.get('plc_var_name', '')} → {m['urdf_joint']}",
                'plc_variable': m.get('plc_var_name', ''),
                'plc_type': m.get('plc_var_type', ''),
                'confidence': m.get('confidence', 0),
                'mapping_tier': m.get('tier', ''),
                'manually_edited': m.get('manually_edited', False),
            }
            if m.get('urdf_joint_paired'):
                axis_entry['paired_joint'] = m['urdf_joint_paired']
            if m.get('value_map'):
                axis_entry['value_map'] = m['value_map']
            config['joints']['axes'].append(axis_entry)

        elif m.get('urdf_sensor'):
            config['sensors'].append({
                'id': m['urdf_sensor'],
                'type': 'sensor',
                'plc_variable': m.get('plc_var_name', ''),
                'plc_type': m.get('plc_var_type', ''),
                'confidence': m.get('confidence', 0),
                'mapping_tier': m.get('tier', ''),
                'manually_edited': m.get('manually_edited', False),
            })

    return {
        'status': 'saved',
        'approved_count': len(approved),
        'rejected_count': len(rejected),
        'config_json': config,
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
