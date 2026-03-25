import { useState, useRef } from 'react';
import axios from 'axios';
import './App.css';

const API_BASE = 'http://localhost:8001';

function App() {
  const [activeTab, setActiveTab] = useState('convert');

  // ── SCL 변환 상태 ──
  const [sclCode, setSclCode] = useState('');
  const [xmlOutput, setXmlOutput] = useState('');
  const [parseResult, setParseResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [status, setStatus] = useState({ type: '', message: '' });
  const [showParse, setShowParse] = useState(true);
  const [settings, setSettings] = useState({
    companyName: '',
    productName: 'SCL_Project',
    productVersion: '1.0',
  });
  const [uploadedFileName, setUploadedFileName] = useState('');
  const fileInputRef = useRef(null);

  // ── 변수 분석 상태 ──
  const [mappingAnalysis, setMappingAnalysis] = useState(null);
  const [showMapping, setShowMapping] = useState(true);
  const [mappingLoading, setMappingLoading] = useState(false);
  const [mappingFileName, setMappingFileName] = useState('');
  const mappingFileRef = useRef(null);

  // ── URDF 매핑 상태 ──
  const [urdfMapping, setUrdfMapping] = useState(null);
  const [urdfLoading, setUrdfLoading] = useState(false);
  const [urdfPlcFileName, setUrdfPlcFileName] = useState('');
  const [urdfFileName, setUrdfFileName] = useState('');
  const urdfPlcFileRef = useRef(null);
  const urdfFileRef = useRef(null);
  const [urdfPlcFile, setUrdfPlcFile] = useState(null);
  const [urdfFile, setUrdfFile] = useState(null);

  // ── Multi-FB 상태 ──
  const [multiMode, setMultiMode] = useState(false);
  const [urdfPlcFiles, setUrdfPlcFiles] = useState([]);
  const [urdfPlcFileNames, setUrdfPlcFileNames] = useState([]);
  const urdfPlcMultiRef = useRef(null);

  // ── DOC 주석 무시 옵션 ──
  const [skipDoc, setSkipDoc] = useState(false);

  // ── 수동 매핑 편집 상태 ──
  const [editMode, setEditMode] = useState(false);
  const [editedMappings, setEditedMappings] = useState([]);
  const [manualMapping, setManualMapping] = useState({ plcVar: '', urdfTarget: '', direction: 'output' });

  // ═══ SCL 변환 핸들러 ═══
  const handleFileUpload = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setUploadedFileName(file.name);
    const reader = new FileReader();
    reader.onload = (ev) => {
      setSclCode(ev.target.result);
      setStatus({ type: 'info', message: `파일 로드됨: ${file.name}` });
    };
    reader.readAsText(file);
  };

  const handleConvert = async () => {
    if (!sclCode.trim()) {
      setStatus({ type: 'error', message: 'SCL 코드를 입력하거나 파일을 업로드해주세요.' });
      return;
    }
    setLoading(true);
    setStatus({ type: 'info', message: '변환 중...' });
    try {
      const formData = new FormData();
      formData.append('code', sclCode);
      formData.append('company_name', settings.companyName);
      formData.append('product_name', settings.productName);
      formData.append('product_version', settings.productVersion);
      const response = await axios.post(`${API_BASE}/api/convert`, formData);
      const data = response.data;
      setXmlOutput(data.xml || '');
      setParseResult(data.parse_result || null);
      if (data.errors && data.errors.length > 0) {
        setStatus({ type: 'error', message: `변환 완료 (에러 ${data.errors.length}건)` });
      } else if (data.warnings && data.warnings.length > 0) {
        setStatus({ type: 'warning', message: `변환 완료 (경고 ${data.warnings.length}건)` });
      } else {
        setStatus({ type: 'success', message: '변환 성공!' });
      }
    } catch (err) {
      const msg = err.response?.data?.error || err.response?.data?.detail || err.message;
      setStatus({ type: 'error', message: `변환 실패: ${msg}` });
    } finally {
      setLoading(false);
    }
  };

  const handleParseOnly = async () => {
    if (!sclCode.trim()) {
      setStatus({ type: 'error', message: 'SCL 코드를 입력해주세요.' });
      return;
    }
    setLoading(true);
    setStatus({ type: 'info', message: '파싱 중...' });
    try {
      const formData = new FormData();
      formData.append('code', sclCode);
      const response = await axios.post(`${API_BASE}/api/parse`, formData);
      setParseResult(response.data);
      setStatus({ type: 'success', message: '파싱 완료!' });
    } catch (err) {
      const msg = err.response?.data?.error || err.message;
      setStatus({ type: 'error', message: `파싱 실패: ${msg}` });
    } finally {
      setLoading(false);
    }
  };

  const handleDownloadXml = () => {
    if (!xmlOutput) return;
    const blob = new Blob([xmlOutput], { type: 'application/xml' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${settings.productName}.xml`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCopyXml = () => {
    if (!xmlOutput) return;
    navigator.clipboard.writeText(xmlOutput);
    setStatus({ type: 'success', message: 'XML이 클립보드에 복사되었습니다.' });
  };

  // ═══ 변수 분석 핸들러 ═══
  const handleMappingUpload = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setMappingFileName(file.name);
    setMappingLoading(true);
    setStatus({ type: 'info', message: '매핑 분석 중...' });
    try {
      const formData = new FormData();
      formData.append('file', file);
      const response = await axios.post(`${API_BASE}/api/analyze-mapping`, formData);
      setMappingAnalysis(response.data);
      setShowMapping(true);
      setStatus({ type: 'success', message: `매핑 분석 완료: ${file.name}` });
    } catch (err) {
      const msg = err.response?.data?.error || err.message;
      setStatus({ type: 'error', message: `매핑 분석 실패: ${msg}` });
      setMappingAnalysis(null);
    } finally {
      setMappingLoading(false);
    }
  };

  const handleAnalyzeCurrentXml = async () => {
    if (!xmlOutput) return;
    setMappingLoading(true);
    setStatus({ type: 'info', message: '현재 XML 매핑 분석 중...' });
    try {
      const blob = new Blob([xmlOutput], { type: 'application/xml' });
      const formData = new FormData();
      formData.append('file', blob, `${settings.productName}.xml`);
      const response = await axios.post(`${API_BASE}/api/analyze-mapping`, formData);
      setMappingAnalysis(response.data);
      setShowMapping(true);
      setMappingFileName(`${settings.productName}.xml (현재)`);
      setStatus({ type: 'success', message: '매핑 분석 완료!' });
    } catch (err) {
      const msg = err.response?.data?.error || err.message;
      setStatus({ type: 'error', message: `매핑 분석 실패: ${msg}` });
    } finally {
      setMappingLoading(false);
    }
  };

  // ═══ URDF 매핑 핸들러 ═══
  const handleUrdfPlcUpload = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setUrdfPlcFileName(file.name);
    setUrdfPlcFile(file);
  };

  const handleUrdfUpload = (e) => {
    const file = e.target.files[0];
    if (!file) return;
    setUrdfFileName(file.name);
    setUrdfFile(file);
  };

  // Multi-FB 파일 업로드
  const handleUrdfPlcMultiUpload = (e) => {
    const files = Array.from(e.target.files);
    if (!files.length) return;
    setUrdfPlcFiles(files);
    setUrdfPlcFileNames(files.map(f => f.name));
  };

  const handleGenerateMapping = async () => {
    // Multi-FB 모드
    if (multiMode) {
      if (urdfPlcFiles.length === 0) {
        setStatus({ type: 'error', message: 'PLCopen XML 파일을 하나 이상 업로드해주세요.' });
        return;
      }
      if (!urdfFile) {
        setStatus({ type: 'error', message: 'URDF 파일을 업로드해주세요.' });
        return;
      }

      setUrdfLoading(true);
      setStatus({ type: 'info', message: `Multi-FB 통합 매핑 생성 중... (${urdfPlcFiles.length}개 파일)` });

      try {
        const formData = new FormData();
        urdfPlcFiles.forEach(f => formData.append('plcopen_files', f));
        formData.append('urdf_file', urdfFile);
        formData.append('skip_doc', skipDoc ? 'true' : 'false');

        const response = await axios.post(`${API_BASE}/api/generate-mapping-multi`, formData);
        setUrdfMapping(response.data);
        setEditMode(false);
        setEditedMappings([]);
        setStatus({ type: 'success', message: `Multi-FB 통합 매핑 완료! (${urdfPlcFiles.length}개 FB)` });
      } catch (err) {
        const msg = err.response?.data?.error || err.message;
        setStatus({ type: 'error', message: `매핑 생성 실패: ${msg}` });
      } finally {
        setUrdfLoading(false);
      }
      return;
    }

    // 단일 모드
    if (!urdfPlcFile && !xmlOutput) {
      setStatus({ type: 'error', message: 'PLCopen XML 파일을 업로드하거나 SCL 변환 탭에서 변환해주세요.' });
      return;
    }
    if (!urdfFile) {
      setStatus({ type: 'error', message: 'URDF 파일을 업로드해주세요.' });
      return;
    }

    setUrdfLoading(true);
    setStatus({ type: 'info', message: 'URDF 매핑 생성 중...' });

    try {
      const formData = new FormData();
      if (urdfPlcFile) {
        formData.append('plcopen_file', urdfPlcFile);
      } else {
        const blob = new Blob([xmlOutput], { type: 'application/xml' });
        formData.append('plcopen_file', blob, `${settings.productName}.xml`);
        setUrdfPlcFileName(`${settings.productName}.xml (변환 결과)`);
      }
      formData.append('urdf_file', urdfFile);
      formData.append('skip_doc', skipDoc ? 'true' : 'false');

      const response = await axios.post(`${API_BASE}/api/generate-mapping`, formData);
      setUrdfMapping(response.data);
      setEditMode(false);
      setEditedMappings([]);
      setStatus({ type: 'success', message: '매핑 생성 완료!' });
    } catch (err) {
      const msg = err.response?.data?.error || err.message;
      setStatus({ type: 'error', message: `매핑 생성 실패: ${msg}` });
    } finally {
      setUrdfLoading(false);
    }
  };

  // ═══ 수동 매핑 편집 핸들러 ═══
  const handleEnterEditMode = () => {
    if (!urdfMapping?.mapping?.mappings) return;
    setEditedMappings(urdfMapping.mapping.mappings.map(m => ({ ...m, status: 'approved' })));
    setEditMode(true);
  };

  const handleToggleMappingStatus = (idx) => {
    setEditedMappings(prev => prev.map((m, i) => {
      if (i !== idx) return m;
      const nextStatus = m.status === 'approved' ? 'rejected' : 'approved';
      return { ...m, status: nextStatus };
    }));
  };

  const handleChangeTarget = (idx, field, value) => {
    setEditedMappings(prev => prev.map((m, i) => {
      if (i !== idx) return m;
      return { ...m, [field]: value, manually_edited: true, confidence: m.confidence, tier: 'M' };
    }));
  };

  const handleAddManualMapping = () => {
    if (!manualMapping.plcVar || !manualMapping.urdfTarget) return;

    const isJoint = manualMapping.direction === 'output';
    const newMapping = {
      plc_var_key: `manual::${manualMapping.plcVar}`,
      plc_var_name: manualMapping.plcVar,
      plc_var_type: '',
      plc_category: isJoint ? 'ACTUATOR' : 'SENSOR',
      plc_pou: 'manual',
      confidence: 1.0,
      tier: 'M',
      tier_name: '수동 매핑',
      reason: '수동 지정',
      status: 'approved',
      manually_edited: true,
      value_map: null,
    };

    if (isJoint) {
      newMapping.urdf_joint = manualMapping.urdfTarget;
      newMapping.urdf_joint_type = '';
      newMapping.urdf_functional_group = '';
    } else {
      newMapping.urdf_sensor = manualMapping.urdfTarget;
    }

    setEditedMappings(prev => [...prev, newMapping]);
    setManualMapping({ plcVar: '', urdfTarget: '', direction: 'output' });
  };

  const handleSaveMapping = async () => {
    setUrdfLoading(true);
    setStatus({ type: 'info', message: '매핑 저장 중...' });

    try {
      const response = await axios.post(`${API_BASE}/api/save-mapping`, {
        mappings: editedMappings,
        urdf_summary: urdfMapping?.urdf_summary || {},
      });

      // config_json 업데이트
      setUrdfMapping(prev => ({
        ...prev,
        config_json: response.data.config_json,
        mapping: {
          ...prev.mapping,
          mappings: editedMappings.filter(m => m.status !== 'rejected'),
          summary: {
            ...prev.mapping.summary,
            total_mappings: editedMappings.filter(m => m.status !== 'rejected').length,
            manually_edited: true,
          },
        },
      }));
      setEditMode(false);
      setStatus({ type: 'success', message: `저장 완료! 승인: ${response.data.approved_count}, 거부: ${response.data.rejected_count}` });
    } catch (err) {
      const msg = err.response?.data?.error || err.message;
      setStatus({ type: 'error', message: `저장 실패: ${msg}` });
    } finally {
      setUrdfLoading(false);
    }
  };

  const handleDownloadConfig = () => {
    if (!urdfMapping?.config_json) return;
    const json = JSON.stringify(urdfMapping.config_json, null, 2);
    const blob = new Blob([json], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'mapping_config.json';
    a.click();
    URL.revokeObjectURL(url);
  };

  // ═══ 공통 유틸 ═══
  const getCategoryBadge = (category) => {
    const colors = {
      'ACTUATOR': '#4caf50', 'DIGITAL_OUTPUT': '#66bb6a', 'ANALOG_OUTPUT': '#81c784',
      'SENSOR': '#42a5f5', 'DIGITAL_INPUT': '#64b5f6', 'ANALOG_INPUT': '#90caf9',
      'ACTUATOR_FEEDBACK': '#ab47bc', 'CONTROL_INPUT': '#ffa726', 'CONTROL_PARAM': '#ff7043',
      'STATUS_OUTPUT': '#78909c', 'INDICATOR': '#ffca28', 'HMI_OUTPUT': '#8d6e63',
      'UNKNOWN_OUTPUT': '#616161', 'OTHER_OUTPUT': '#616161', 'OTHER_INPUT': '#616161',
      'LOCAL': '#424242',
    };
    const color = colors[category] || '#616161';
    return <span className="category-badge" style={{ background: color }}>{category}</span>;
  };

  const getConfidenceBadge = (conf) => {
    let color = '#f44336';
    let label = '낮음';
    if (conf >= 0.7) { color = '#4caf50'; label = '높음'; }
    else if (conf >= 0.4) { color = '#ff9800'; label = '중간'; }
    return (
      <span className="confidence-badge" style={{ background: color }}>
        {(conf * 100).toFixed(0)}% {label}
      </span>
    );
  };

  const getTierBadge = (tier) => {
    const colors = { 'A': '#7c4dff', 'B': '#00bcd4', 'C': '#ff9800', 'M': '#e91e63' };
    const names = { 'A': 'DOC 직접', 'B': '시맨틱', 'C': '추론', 'M': '수동' };
    return (
      <span className="tier-badge" style={{ background: colors[tier] || '#616161' }}>
        Tier {tier}: {names[tier] || '?'}
      </span>
    );
  };

  // ═══════════════ 렌더링 ═══════════════
  return (
    <div className="app-layout">
      {/* 사이드바 */}
      <nav className="sidebar">
        <div className="sidebar-header">
          <h1>PLC Tools</h1>
          <p>PLCopen TC6</p>
        </div>
        <ul className="sidebar-nav">
          <li className={activeTab === 'convert' ? 'active' : ''} onClick={() => setActiveTab('convert')}>
            <span className="nav-icon">📝</span>
            <span className="nav-text">SCL 변환</span>
          </li>
          <li className={activeTab === 'analyze' ? 'active' : ''} onClick={() => setActiveTab('analyze')}>
            <span className="nav-icon">🔍</span>
            <span className="nav-text">변수 분석</span>
          </li>
          <li className={activeTab === 'mapping' ? 'active' : ''} onClick={() => setActiveTab('mapping')}>
            <span className="nav-icon">🔗</span>
            <span className="nav-text">URDF 매핑</span>
          </li>
        </ul>
        <div className="sidebar-footer">
          {status.message && (
            <div className={`sidebar-status status-${status.type}`}>
              {status.message}
            </div>
          )}
        </div>
      </nav>

      {/* 메인 콘텐츠 */}
      <main className="main-content">
        {/* ═══ 탭 1: SCL 변환 ═══ */}
        {activeTab === 'convert' && (
          <div className="tab-content">
            <div className="content-header">
              <h2>SCL → PLCopen XML Converter</h2>
              <p>Siemens SCL to PLCopen XML TC6 v2.01</p>
            </div>

            {/* Settings */}
            <div className="settings-bar">
              <label>회사명</label>
              <input value={settings.companyName} onChange={(e) => setSettings({ ...settings, companyName: e.target.value })} placeholder="Company Name" />
              <label>프로젝트명</label>
              <input value={settings.productName} onChange={(e) => setSettings({ ...settings, productName: e.target.value })} />
              <label>버전</label>
              <input value={settings.productVersion} onChange={(e) => setSettings({ ...settings, productVersion: e.target.value })} style={{ width: '80px' }} />
            </div>

            {/* Action bar */}
            <div className="action-bar">
              <div className="file-upload">
                <label className="file-label" htmlFor="scl-file">📁 파일 업로드</label>
                <input id="scl-file" ref={fileInputRef} type="file" accept=".scl,.txt,.st" onChange={handleFileUpload} />
                {uploadedFileName && <span className="filename">{uploadedFileName}</span>}
              </div>
              <button className="btn btn-primary" onClick={handleConvert} disabled={loading}>
                {loading ? <><span className="loading"></span>변환 중...</> : '🔄 변환'}
              </button>
              <button className="btn btn-secondary" onClick={handleParseOnly} disabled={loading}>🔍 파싱만</button>
              {xmlOutput && (
                <>
                  <button className="btn btn-secondary" onClick={handleDownloadXml}>⬇️ XML 다운로드</button>
                  <button className="btn btn-secondary" onClick={handleCopyXml}>📋 복사</button>
                </>
              )}
            </div>

            {/* Main panels */}
            <div className="main-panels">
              <div className="panel">
                <div className="panel-header">
                  <h2>SCL Input</h2>
                  <span style={{ color: '#888', fontSize: '0.8rem' }}>{sclCode.split('\n').length} lines</span>
                </div>
                <div className="panel-body">
                  <textarea
                    className="code-editor"
                    value={sclCode}
                    onChange={(e) => setSclCode(e.target.value)}
                    placeholder={`// SCL 코드를 입력하거나 파일을 업로드하세요.\n\nFUNCTION_BLOCK "FB_Example"\nVAR_INPUT\n    bStart : BOOL;\nEND_VAR\nBEGIN\n    // ...\nEND_FUNCTION_BLOCK`}
                    spellCheck={false}
                  />
                </div>
              </div>
              <div className="panel">
                <div className="panel-header">
                  <h2>PLCopen XML Output</h2>
                  <span style={{ color: '#888', fontSize: '0.8rem' }}>{xmlOutput ? `${xmlOutput.split('\n').length} lines` : 'empty'}</span>
                </div>
                <div className="panel-body">
                  <pre className="xml-output">{xmlOutput || '// 변환 결과가 여기에 표시됩니다.'}</pre>
                </div>
              </div>
            </div>

            {/* Parse Result */}
            {parseResult && (
              <div className="parse-section">
                <div className="parse-panel">
                  <div className="panel-header" onClick={() => setShowParse(!showParse)}>
                    <h2>
                      <span className={`toggle-arrow ${showParse ? 'open' : ''}`}>▶</span> 파싱 결과
                    </h2>
                    <span style={{ color: '#888', fontSize: '0.8rem' }}>{parseResult.pous ? `${parseResult.pous.length} POU(s)` : ''}</span>
                  </div>
                  {showParse && (
                    <div className="parse-content">
                      {parseResult.warnings?.length > 0 && (
                        <div style={{ marginBottom: '12px' }}>
                          {parseResult.warnings.map((w, i) => <div key={i} className="status-warning" style={{ fontSize: '0.85rem', marginBottom: '4px' }}>⚠️ {w}</div>)}
                        </div>
                      )}
                      {parseResult.errors?.length > 0 && (
                        <div style={{ marginBottom: '12px' }}>
                          {parseResult.errors.map((e, i) => <div key={i} className="status-error" style={{ fontSize: '0.85rem', marginBottom: '4px' }}>❌ {e}</div>)}
                        </div>
                      )}
                      {parseResult.pous?.map((pou, idx) => (
                        <div key={idx} className="pou-card">
                          <h3>{pou.name} <span>({pou.type})</span>{pou.body_lines > 0 && <span> — Body: {pou.body_lines} lines</span>}</h3>
                          {Object.entries(pou.variables || {}).map(([blockType, vars]) => (
                            <div key={blockType}>
                              <div className="var-block-title">{blockType}</div>
                              <table className="var-table">
                                <thead><tr><th>이름</th><th>타입</th><th>초기값</th><th>주석</th></tr></thead>
                                <tbody>
                                  {vars.map((v, vi) => (
                                    <tr key={vi}><td>{v.name}</td><td>{v.type}</td><td>{v.initial_value || '-'}</td><td style={{ color: '#888' }}>{v.comment || '-'}</td></tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          ))}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        )}

        {/* ═══ 탭 2: 변수 분석 ═══ */}
        {activeTab === 'analyze' && (
          <div className="tab-content">
            <div className="content-header">
              <h2>🔍 매핑 분석기 (Mapping Analyzer)</h2>
              <p>PLCopen XML 변수 분류 및 매핑 가능성 분석</p>
            </div>

            <div className="action-bar">
              <div className="file-upload">
                <label className="file-label" htmlFor="mapping-file">📁 XML 파일 업로드</label>
                <input id="mapping-file" ref={mappingFileRef} type="file" accept=".xml" onChange={handleMappingUpload} />
                {mappingFileName && <span className="filename">{mappingFileName}</span>}
              </div>
              {xmlOutput && (
                <button className="btn btn-primary btn-small" onClick={handleAnalyzeCurrentXml} disabled={mappingLoading}>
                  {mappingLoading ? <><span className="loading"></span>분석 중...</> : '⚡ 현재 XML 분석'}
                </button>
              )}
            </div>

            {mappingAnalysis && (
              <div className="mapping-content">
                <div className="panel-header" onClick={() => setShowMapping(!showMapping)} style={{ cursor: 'pointer' }}>
                  <h2>
                    <span className={`toggle-arrow ${showMapping ? 'open' : ''}`}>▶</span> 분석 결과 — {mappingAnalysis.file}
                  </h2>
                  <span style={{ color: '#888', fontSize: '0.8rem' }}>{mappingAnalysis.pous?.length || 0} POU(s)</span>
                </div>
                {showMapping && (
                  <div className="mapping-results">
                    {mappingAnalysis.summary && (
                      <div className="mapping-summary">
                        <div className="summary-item">
                          <span className="summary-label">전체 변수</span>
                          <span className="summary-value">{mappingAnalysis.summary.total_variables}</span>
                        </div>
                        <div className="summary-item">
                          <span className="summary-label">매핑 가능 출력</span>
                          <span className="summary-value" style={{ color: '#4caf50' }}>{mappingAnalysis.summary.mappable_outputs_count}</span>
                        </div>
                        <div className="summary-item">
                          <span className="summary-label">매핑 가능 입력</span>
                          <span className="summary-value" style={{ color: '#42a5f5' }}>{mappingAnalysis.summary.mappable_inputs_count}</span>
                        </div>
                        {mappingAnalysis.summary.required_physical_devices?.length > 0 && (
                          <div className="summary-devices">
                            <span className="summary-label">필요 물리 장치: </span>
                            {mappingAnalysis.summary.required_physical_devices.map((d, i) => <span key={i} className="device-tag">{d}</span>)}
                          </div>
                        )}
                      </div>
                    )}

                    {mappingAnalysis.pous?.map((pou, idx) => (
                      <div key={idx} className="pou-card">
                        <h3>{pou.pou_name} <span>({pou.pou_type})</span></h3>
                        {pou.mappable_outputs?.length > 0 && (
                          <div className="mapping-group">
                            <div className="var-block-title" style={{ color: '#4caf50' }}>✅ 매핑 가능 출력 ({pou.mappable_outputs.length})</div>
                            <table className="var-table mapping-table">
                              <thead><tr><th>변수명</th><th>타입</th><th>분류</th><th>키워드</th><th>추천 조인트</th></tr></thead>
                              <tbody>
                                {pou.mappable_outputs.map((v, vi) => (
                                  <tr key={vi} className="mappable-row">
                                    <td>{v.name}</td><td>{v.type}</td><td>{getCategoryBadge(v.category)}</td>
                                    <td>{v.keywords?.actuator_keywords?.map((k, ki) => <span key={ki} className="kw-tag kw-actuator">{k.keyword}</span>)}</td>
                                    <td style={{ color: '#ffa726' }}>{v.recommended_joint || '-'}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                        {pou.mappable_inputs?.length > 0 && (
                          <div className="mapping-group">
                            <div className="var-block-title" style={{ color: '#42a5f5' }}>📡 매핑 가능 입력 ({pou.mappable_inputs.length})</div>
                            <table className="var-table mapping-table">
                              <thead><tr><th>변수명</th><th>타입</th><th>분류</th><th>키워드</th></tr></thead>
                              <tbody>
                                {pou.mappable_inputs.map((v, vi) => (
                                  <tr key={vi} className="mappable-row">
                                    <td>{v.name}</td><td>{v.type}</td><td>{getCategoryBadge(v.category)}</td>
                                    <td>{v.keywords?.sensor_keywords?.map((k, ki) => <span key={ki} className="kw-tag kw-sensor">{k.keyword}</span>)}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        )}
                        {pou.variables && Object.entries(pou.variables).map(([direction, vars]) => (
                          vars.length > 0 && (
                            <div key={direction} className="mapping-group">
                              <div className="var-block-title">
                                {direction === 'output' ? '📤 OUTPUT' : direction === 'input' ? '📥 INPUT' : '📦 LOCAL'} 전체 ({vars.length})
                              </div>
                              <table className="var-table mapping-table">
                                <thead><tr><th>변수명</th><th>타입</th><th>분류</th><th>매핑</th></tr></thead>
                                <tbody>
                                  {vars.map((v, vi) => (
                                    <tr key={vi} className={v.mappable ? 'mappable-row' : ''}>
                                      <td>{v.name}</td><td>{v.type}</td><td>{getCategoryBadge(v.category)}</td>
                                      <td style={{ textAlign: 'center' }}>{v.mappable ? '✅' : '—'}</td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          )
                        ))}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {/* ═══ 탭 3: URDF 매핑 ═══ */}
        {activeTab === 'mapping' && (
          <div className="tab-content">
            <div className="content-header">
              <h2>🔗 PLC ↔ URDF 매핑</h2>
              <p>PLCopen XML 변수를 URDF 조인트/센서에 자동 매핑</p>
            </div>

            {/* 모드 토글 */}
            <div className="mode-toggle">
              <label className={`toggle-label ${!multiMode ? 'active' : ''}`} onClick={() => setMultiMode(false)}>
                단일 FB
              </label>
              <label className={`toggle-label ${multiMode ? 'active' : ''}`} onClick={() => setMultiMode(true)}>
                Multi-FB 통합
              </label>
            </div>

            <div className="skip-doc-toggle">
              <label>
                <input type="checkbox" checked={skipDoc} onChange={(e) => setSkipDoc(e.target.checked)} />
                DOC 주석 무시 (Tier B 시맨틱 매칭만 사용)
              </label>
            </div>

            <div className="action-bar urdf-action-bar">
              {!multiMode ? (
                /* 단일 모드 */
                <div className="file-upload">
                  <label className="file-label" htmlFor="urdf-plc-file">📁 PLCopen XML</label>
                  <input id="urdf-plc-file" ref={urdfPlcFileRef} type="file" accept=".xml" onChange={handleUrdfPlcUpload} />
                  {urdfPlcFileName && <span className="filename">{urdfPlcFileName}</span>}
                  {!urdfPlcFile && xmlOutput && <span className="filename hint">또는 변환 결과 사용 가능</span>}
                </div>
              ) : (
                /* Multi-FB 모드 */
                <div className="file-upload">
                  <label className="file-label" htmlFor="urdf-plc-multi">📁 PLCopen XML (복수)</label>
                  <input id="urdf-plc-multi" ref={urdfPlcMultiRef} type="file" accept=".xml" multiple onChange={handleUrdfPlcMultiUpload} />
                  {urdfPlcFileNames.length > 0 && (
                    <span className="filename">{urdfPlcFileNames.length}개 파일: {urdfPlcFileNames.join(', ')}</span>
                  )}
                </div>
              )}
              <div className="file-upload">
                <label className="file-label" htmlFor="urdf-file">📁 URDF 파일</label>
                <input id="urdf-file" ref={urdfFileRef} type="file" accept=".urdf,.xml" onChange={handleUrdfUpload} />
                {urdfFileName && <span className="filename">{urdfFileName}</span>}
              </div>
              <button className="btn btn-primary" onClick={handleGenerateMapping}
                disabled={urdfLoading || (multiMode ? urdfPlcFiles.length === 0 : (!urdfPlcFile && !xmlOutput)) || !urdfFile}>
                {urdfLoading ? <><span className="loading"></span>매핑 생성 중...</> : '🔗 매핑 생성'}
              </button>
            </div>

            {urdfMapping && (
              <div className="urdf-mapping-results">
                {/* 요약 카드 */}
                <div className="urdf-summary-grid">
                  <div className="urdf-summary-card">
                    <h3>PLC 분석</h3>
                    <div className="summary-stats">
                      <div><span className="stat-label">전체 변수</span><span className="stat-value">{urdfMapping.plc_summary?.total_variables || 0}</span></div>
                      <div><span className="stat-label">매핑 가능</span><span className="stat-value" style={{color:'#4caf50'}}>{(urdfMapping.plc_summary?.mappable_outputs_count || 0) + (urdfMapping.plc_summary?.mappable_inputs_count || 0)}</span></div>
                      {urdfMapping.multi_fb && (
                        <div><span className="stat-label">FB 수</span><span className="stat-value" style={{color:'#e91e63'}}>{urdfMapping.mapping?.summary?.fb_count || urdfMapping.plc_files?.length || 0}</span></div>
                      )}
                    </div>
                  </div>
                  <div className="urdf-summary-card">
                    <h3>URDF 분석</h3>
                    <div className="summary-stats">
                      <div><span className="stat-label">로봇</span><span className="stat-value-text">{urdfMapping.urdf_summary?.robot_name || '?'}</span></div>
                      <div><span className="stat-label">이동 조인트</span><span className="stat-value">{urdfMapping.urdf_summary?.movable_joints || 0}</span></div>
                      <div><span className="stat-label">센서</span><span className="stat-value">{urdfMapping.urdf_summary?.sensors || 0}</span></div>
                    </div>
                  </div>
                  <div className="urdf-summary-card highlight">
                    <h3>매핑 결과</h3>
                    <div className="summary-stats">
                      <div><span className="stat-label">총 매핑</span><span className="stat-value">{urdfMapping.mapping?.summary?.total_mappings || 0}</span></div>
                      <div><span className="stat-label">높은 신뢰도</span><span className="stat-value" style={{color:'#4caf50'}}>{urdfMapping.mapping?.summary?.high_confidence || 0}</span></div>
                      <div><span className="stat-label">미매핑 PLC</span><span className="stat-value" style={{color:'#ff9800'}}>{urdfMapping.mapping?.summary?.unmapped_plc_count || 0}</span></div>
                      <div><span className="stat-label">미매핑 URDF</span><span className="stat-value" style={{color:'#ff9800'}}>{urdfMapping.mapping?.summary?.unmapped_urdf_count || 0}</span></div>
                      {urdfMapping.mapping?.summary?.non_physical_count > 0 && (
                        <div><span className="stat-label">비물리적</span><span className="stat-value" style={{color:'#666'}}>{urdfMapping.mapping.summary.non_physical_count}</span></div>
                      )}
                    </div>
                  </div>
                </div>

                {/* Multi-FB 요약 */}
                {urdfMapping.mapping?.summary?.fb_mapping_summary && (
                  <div className="fb-summary-section">
                    <h3>📦 FB별 매핑 요약</h3>
                    <div className="fb-summary-grid">
                      {Object.entries(urdfMapping.mapping.summary.fb_mapping_summary).map(([fb, info], i) => (
                        <div key={i} className="fb-summary-item">
                          <span className="fb-name">{fb}</span>
                          <span className="fb-stat">매핑: {info.count}</span>
                          <span className="fb-stat" style={{color:'#4caf50'}}>높음: {info.high}</span>
                          <span className="fb-stat" style={{color:'#ff9800'}}>중간: {info.medium}</span>
                          <span className="fb-stat" style={{color:'#f44336'}}>낮음: {info.low}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* 쌍 조인트 정보 */}
                {urdfMapping.mapping?.summary?.paired_joints && Object.keys(urdfMapping.mapping.summary.paired_joints).length > 0 && (
                  <div className="paired-joints-section">
                    <h3>🔗 쌍 조인트 감지</h3>
                    <div className="paired-joints-list">
                      {Object.entries(urdfMapping.mapping.summary.paired_joints).map(([label, joints], i) => (
                        <div key={i} className="paired-item">
                          <span className="paired-label">{label}</span>
                          <span className="paired-joints">{joints.join(' ↔ ')}</span>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* 매핑 테이블 — 편집 모드 지원 */}
                {(editMode ? editedMappings : urdfMapping.mapping?.mappings)?.length > 0 && (
                  <div className="urdf-mapping-table-section">
                    <div className="section-header">
                      <h3>{editMode ? '✏️ 매핑 편집 모드' : '✅ 자동 매핑 결과'} ({(editMode ? editedMappings : urdfMapping.mapping.mappings).length})</h3>
                      <div className="section-actions">
                        {!editMode ? (
                          <>
                            <button className="btn btn-secondary btn-small" onClick={handleEnterEditMode}>✏️ 편집</button>
                            <button className="btn btn-secondary btn-small" onClick={handleDownloadConfig}>⬇️ config.json</button>
                          </>
                        ) : (
                          <>
                            <button className="btn btn-primary btn-small" onClick={handleSaveMapping} disabled={urdfLoading}>
                              {urdfLoading ? '저장 중...' : '💾 저장'}
                            </button>
                            <button className="btn btn-secondary btn-small" onClick={() => { setEditMode(false); setEditedMappings([]); }}>❌ 취소</button>
                          </>
                        )}
                      </div>
                    </div>
                    <table className="var-table mapping-table urdf-table">
                      <thead>
                        <tr>
                          {editMode && <th>상태</th>}
                          <th>Tier</th>
                          <th>PLC 변수</th>
                          <th>타입</th>
                          <th>분류</th>
                          <th>→</th>
                          <th>URDF 대상</th>
                          <th>조인트 타입</th>
                          <th>신뢰도</th>
                          <th>매칭 근거</th>
                          {editMode && <th>조작</th>}
                        </tr>
                      </thead>
                      <tbody>
                        {(editMode ? editedMappings : urdfMapping.mapping.mappings).map((m, i) => (
                          <tr key={i} className={
                            editMode && m.status === 'rejected' ? 'rejected-row' :
                            m.confidence >= 0.7 ? 'mappable-row' : m.confidence >= 0.4 ? 'medium-row' : 'low-row'
                          }>
                            {editMode && (
                              <td>
                                <button
                                  className={`status-toggle ${m.status}`}
                                  onClick={() => handleToggleMappingStatus(i)}
                                  title={m.status === 'approved' ? '거부하기' : '승인하기'}
                                >
                                  {m.status === 'approved' ? '✅' : '❌'}
                                </button>
                              </td>
                            )}
                            <td>{getTierBadge(m.tier)}</td>
                            <td className="mono">{m.plc_var_name}</td>
                            <td>{m.plc_var_type}</td>
                            <td>{getCategoryBadge(m.plc_category)}</td>
                            <td style={{textAlign:'center',color:'#7c8dff'}}>→</td>
                            <td className="mono">
                              {editMode ? (
                                <select
                                  className="edit-select"
                                  value={m.urdf_joint || m.urdf_sensor || ''}
                                  onChange={(e) => {
                                    const val = e.target.value;
                                    // 조인트인지 센서인지 판별
                                    const allJoints = urdfMapping.mapping?.mappings?.map(x => x.urdf_joint).filter(Boolean) || [];
                                    const unmappedJoints = urdfMapping.mapping?.unmapped_urdf?.filter(x => x.type !== 'sensor').map(x => x.name) || [];
                                    const isJoint = [...allJoints, ...unmappedJoints].includes(val);
                                    if (isJoint) {
                                      handleChangeTarget(i, 'urdf_joint', val);
                                      handleChangeTarget(i, 'urdf_sensor', undefined);
                                    } else {
                                      handleChangeTarget(i, 'urdf_sensor', val);
                                      handleChangeTarget(i, 'urdf_joint', undefined);
                                    }
                                  }}
                                >
                                  <option value={m.urdf_joint || m.urdf_sensor || ''}>{m.urdf_joint || m.urdf_sensor || '-'}</option>
                                  {urdfMapping.mapping?.unmapped_urdf?.map((u, ui) => (
                                    <option key={ui} value={u.name}>{u.name} ({u.type})</option>
                                  ))}
                                </select>
                              ) : (
                                <>
                                  {m.urdf_joint || m.urdf_sensor || '-'}
                                  {m.urdf_joint_paired && <span className="paired-badge">+{m.urdf_joint_paired}</span>}
                                </>
                              )}
                            </td>
                            <td>{m.urdf_joint_type || 'sensor'}</td>
                            <td>{getConfidenceBadge(m.confidence)}</td>
                            <td className="reason-cell">{m.reason}</td>
                            {editMode && (
                              <td>
                                <button className="btn-icon" onClick={() => {
                                  setEditedMappings(prev => prev.filter((_, idx) => idx !== i));
                                }} title="삭제">🗑️</button>
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>

                    {/* 수동 매핑 추가 (편집 모드) */}
                    {editMode && (
                      <div className="manual-add-section">
                        <h4>➕ 수동 매핑 추가</h4>
                        <div className="manual-add-form">
                          <select value={manualMapping.direction} onChange={e => setManualMapping(prev => ({ ...prev, direction: e.target.value }))}>
                            <option value="output">출력→조인트</option>
                            <option value="input">입력→센서</option>
                          </select>
                          <select value={manualMapping.plcVar} onChange={e => setManualMapping(prev => ({ ...prev, plcVar: e.target.value }))}>
                            <option value="">PLC 변수 선택...</option>
                            {urdfMapping.mapping?.unmapped_plc?.filter(u => !u.non_physical).map((u, i) => (
                              <option key={i} value={u.name}>{u.name} ({u.category})</option>
                            ))}
                          </select>
                          <select value={manualMapping.urdfTarget} onChange={e => setManualMapping(prev => ({ ...prev, urdfTarget: e.target.value }))}>
                            <option value="">URDF 대상 선택...</option>
                            {urdfMapping.mapping?.unmapped_urdf?.map((u, i) => (
                              <option key={i} value={u.name}>{u.name} ({u.type})</option>
                            ))}
                          </select>
                          <button className="btn btn-primary btn-small" onClick={handleAddManualMapping}
                            disabled={!manualMapping.plcVar || !manualMapping.urdfTarget}>
                            ➕ 추가
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Value Map 상세 */}
                {(editMode ? editedMappings : urdfMapping.mapping?.mappings)?.some(m => m.value_map && m.status !== 'rejected') && (
                  <div className="value-map-section">
                    <h3>📐 값 변환 맵</h3>
                    <div className="value-map-grid">
                      {(editMode ? editedMappings : urdfMapping.mapping.mappings).filter(m => m.value_map && m.status !== 'rejected').map((m, i) => (
                        <div key={i} className="value-map-card">
                          <div className="vm-header">{m.plc_var_name} → {m.urdf_joint || m.urdf_sensor}</div>
                          <div className="vm-body">
                            <div className="vm-type">{m.value_map.type}</div>
                            <div className="vm-desc">{m.value_map.description}</div>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {/* 미매핑 */}
                <div className="unmapped-section">
                  {urdfMapping.mapping?.unmapped_plc?.length > 0 && (
                    <div className="unmapped-card">
                      <h3>⚠️ 미매핑 PLC 변수 ({urdfMapping.mapping.unmapped_plc.filter(u => !u.non_physical).length})</h3>
                      <div className="unmapped-list">
                        {urdfMapping.mapping.unmapped_plc.filter(u => !u.non_physical).map((u, i) => (
                          <div key={i} className="unmapped-item">
                            <span className="mono">{u.name}</span>
                            {getCategoryBadge(u.category)}
                            <span className="unmapped-type">{u.direction || ''}</span>
                            <span className="unmapped-pou">{u.pou}</span>
                          </div>
                        ))}
                      </div>
                      {urdfMapping.mapping.unmapped_plc.some(u => u.non_physical) && (
                        <>
                          <h4 className="non-physical-title">💡 비물리적 변수 (매핑 불필요)</h4>
                          <div className="unmapped-list">
                            {urdfMapping.mapping.unmapped_plc.filter(u => u.non_physical).map((u, i) => (
                              <div key={i} className="unmapped-item non-physical">
                                <span className="mono">{u.name}</span>
                                {getCategoryBadge(u.category)}
                              </div>
                            ))}
                          </div>
                        </>
                      )}
                    </div>
                  )}
                  {urdfMapping.mapping?.unmapped_urdf?.length > 0 && (
                    <div className="unmapped-card">
                      <h3>⚠️ 미매핑 URDF 요소 ({urdfMapping.mapping.unmapped_urdf.length})</h3>
                      <div className="unmapped-list">
                        {urdfMapping.mapping.unmapped_urdf.map((u, i) => (
                          <div key={i} className="unmapped-item">
                            <span className="mono">{u.name}</span>
                            <span className="unmapped-type">{u.type}</span>
                            {u.functional_group && <span className="unmapped-group">{u.functional_group}</span>}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </div>
              </div>
            )}
          </div>
        )}
      </main>
    </div>
  );
}

export default App;
