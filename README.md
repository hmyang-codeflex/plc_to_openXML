# SCL to PLCopen XML Converter

Siemens SCL(Structured Control Language) → PLCopen XML TC6 v2.01 변환 + PLC↔URDF 자동 매핑 웹 애플리케이션

## 프로젝트 구조

```
scl_to_plcopen/
├── backend/                    # FastAPI 백엔드
│   ├── main.py                 # API 엔드포인트
│   ├── scl_parser.py           # SCL 코드 파서
│   ├── scl_transpiler.py       # Siemens SCL → IEC ST 트랜스파일러
│   ├── xml_generator.py        # PLCopen XML 생성기 (PLC_PRG 자동 생성 포함)
│   ├── plcopen_var_extractor.py # PLCopen XML 변수 추출기
│   ├── plc_code_analyzer.py    # PLC 코드 본문 분석기 (변수 관계 추출)
│   ├── urdf_parser.py          # URDF 파서
│   ├── mapping_engine.py       # PLC 변수 ↔ URDF 조인트/링크 매핑 엔진
│   └── requirements.txt        # Python 의존성
├── frontend/                   # React + Vite 프론트엔드
│   ├── src/
│   │   ├── App.jsx             # 메인 앱 컴포넌트
│   │   ├── App.css             # 스타일
│   │   └── main.jsx            # 엔트리포인트
│   ├── package.json
│   └── vite.config.js
├── test_scl/                   # 테스트용 SCL 파일 모음
├── tc6_xml_v201.xsd            # PLCopen XML 스키마 (XSD 검증용)
└── test_*.py                   # 테스트 스크립트
```

## 빠른 시작

### 1. 백엔드 실행

```bash
cd backend
pip install -r requirements.txt
uvicorn main:app --host 0.0.0.0 --port 8001 --reload
```

### 2. 프론트엔드 실행

```bash
cd frontend
npm install
npm run dev
```

브라우저에서 `http://localhost:5173` 접속

## 주요 기능

### SCL → PLCopen XML 변환
- Siemens SCL 코드를 IEC 61131-3 표준 PLCopen XML로 변환
- Siemens 전용 구문(`#`, `REGION`, `:=` 초기값 등) 자동 트랜스파일
- CODESYS 임포트 및 시뮬레이션 지원 (PLC_PRG 래퍼 자동 생성)
- XSD 스키마 검증 통과율 100% (422/422)

### PLC 변수 ↔ URDF 매핑
- PLCopen XML에서 변수 자동 추출
- URDF 파일에서 조인트/링크 파싱
- 코드 구조 분석 기반 의미론적 매핑 (DOC 주석 없이도 동작)
- 단일 FB / 다중 FB 모드 지원

## API 엔드포인트

| Method | Path | 설명 |
|--------|------|------|
| POST | `/api/convert` | SCL → PLCopen XML 변환 |
| POST | `/api/mapping` | PLC↔URDF 단일 FB 매핑 |
| POST | `/api/mapping/multi` | PLC↔URDF 다중 FB 매핑 |

## 기술 스택

- **Backend**: Python 3.10+, FastAPI, lxml
- **Frontend**: React 19, Vite, Axios
- **표준**: IEC 61131-3, PLCopen XML TC6 v2.01
