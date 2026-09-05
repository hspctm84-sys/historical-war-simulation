# NOVEL UNIVERSE OS & HISTORICAL WAR SIMULATION ISOLATION CHARTER
**소설 프로세스와 전쟁 시뮬레이션의 독립 프로세스 및 세션 격리 헌장**

- **작성일자**: 2026-09-05
- **제정 주체**: Antigravity (Supervising Architect)
- **적용 시스템**: D:\AI\Novel-Universe-OS & D:\AI\Historical-War-Simulation
- **상태**: **영구 구속력을 갖는 아키텍처 불변 원칙 (Immutable Architectural Directive)**

---

## 1. 제정 목적
본 헌장은 **소설 창작·개작 프로세스**와 **역사 전쟁 시뮬레이션 시스템**이 각자의 고유한 목표를 달성할 수 있도록 프로세스, 세션, 데이터베이스, 런타임 환경을 완전히 독립 분리하고, 상호 오염이나 불필요한 결합을 원천 방지하는 것을 목적으로 한다.

---

## 2. 두 시스템의 독립적 존재 의의 및 목적

### 2.1 소설 프로세스 (Novel Universe OS)
- **존재 목적**: 이미 기획·설계되었거나 집필 중인 장대한 소설( 해인 등 대하 소설 및 유니버스 시리즈)을 다양한 AI(Qwen, Claude, DeepSeek, Antigravity)와 13대 표준 레퍼런스, 문체·스타일 엔진을 통해 정밀하게 다듬고 완성하는 것.
- **핵심 역량**: 인물 내면 심리, 플롯 구조, 서사 긴장감, 철학·신학·신화적 깊이, 능력 체계의 일관성, 문학적 문체 재현.
- **권한 영역**: D:\AI\Novel-Universe-OS

### 2.2 전쟁 시뮬레이션 (Historical War Simulation)
- **존재 목적**: 역사적 문헌에 기록된 실제 전쟁(귀주대첩, 한산도대첩 등)의 기록, 부대 편제, 지형, 물류, 시간대별 기동을 시뮬레이션하여 시각적으로 검증하는 것.
- **핵심 역량**: 군사 사료 실증, GIS 지형 분석(QGIS, MapLibre), 결정론적/확률적 전술 시뮬레이션, 3D/2D 전술 뷰어.
- **권한 영역**: D:\AI\Historical-War-Simulation

---

## 3. 완전 독립 격리 규칙 (Isolation Directives)

1. **프로세스 및 런타임 분리**:
   - 두 시스템은 가상환경(.venv), 종속성 패키지, 프로세스 PID를 절대로 공유하지 않는다.
   - 단일 모델 추론 슬롯(ig_model_slot.json)을 이용하더라도, 실행 컨텍스트와 프롬프트는 완전히 별도의 세션 파일로 격리한다.

2. **세션 및 대화 컨텍스트 격리**:
   - 소설 집필 세션(에이전트 대화, 메모리, 프롬프트)에 전쟁 시뮬레이션의 디버깅 세션이나 전술 계산 컨텍스트가 혼입되어서는 안 된다.
   - 반대로 전쟁 시뮬레이션의 계산 루프에 소설 설정이나 허구적 플롯이 개입하여 역사 실증 데이터를 왜곡해서는 안 된다.

3. **데이터베이스 격리**:
   - 소설 OS의 표준 정본 DB: Novel-Universe-OS\db\novel_universe.db (SQLite + FTS)
   - 전쟁 시뮬레이션의 데이터: Historical-War-Simulation\data\ 및 전술 시나리오 스키마
   - 상호 직접 DB 접근(Direct Table JOIN/Cross-Query)을 엄격히 금지한다.

4. **연계 평가 전 결합 금지**:
   - 두 시스템 각각의 독립적인 성능, 안정성, 산출물 품질이 충분히 검증되기 전까지 어떠한 형태의 자동 연동(Tight Coupling)도 수행하지 않는다.

---

## 4. 사료 연계 인터페이스 (Clean Boundary Interface)

> **역사서 속 설화·신화와 군사 기록의 분리 수집 원칙**:
> - 삼국사기, 삼국유사, 고려사, 조선왕조실록, 야사 등 한반도 역사서에는 순수 군사·정치 기록 외에도 **구전, 전승, 신화, 설화, 전래동화, 기이한 이인(異人), 천문 이변** 기록이 방대하게 존재한다.
> - **분류 기준**:
>   - 병력 수, 무기, 전술, 이동 경로, 기상 등 실제 전황: Historical-War-Simulation 전용
>   - 건국 신화, 도술/이적, 용·도깨비·환수 전승, 민간 설화: Novel-Universe-OS\references\canonical_13_domains\13_Korean_Folklore_OralTraditions 로 단방향 추출하여 적재.
> - 이로써 전쟁 시뮬레이션의 실증성과 소설 엔진의 상상력·신화적 깊이를 동시에 보존한다.

---

## 5. 향후 협업 모드 (Future Decoupled Collaboration)
향후 두 엔진이 협업할 경우에도 독립 구조는 변경되지 않으며, 오직 다음과 같은 **비동기 파일 교환(Loose Decoupling)** 방식으로만 연계된다:
- War Sim: 특정 전투 시뮬레이션 완료 후 정형화된 JSON/Markdown 요약 보고서(attle_summary.json)를 발행.
- Novel OS: 해당 보고서를 하나의 역사적 배경 레퍼런스(P1 Reference)로 읽어들여 소설 속 묘사나 인물의 배경 서사로 가공.
