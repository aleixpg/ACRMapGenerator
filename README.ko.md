<img src="assets/icon/acrmg.svg" alt="" width="96" align="right">

# ACR Map Generator

[English](README.md) | **한국어**

공개 지리 데이터(항공 LiDAR 지형과 OpenStreetMap 도로)로 **Assetto Corsa Rally**용 랠리 스테이지를 만드는 도구입니다.

[![앱 Pacenotes 단계: 지도에서 스테이지를 따라 코드라이버 콜을 재생하는 화면, 오른쪽에 다음 콜 카드, 아래에 고도](docs/media/app-step3-play.jpg)](docs/media/app-step3-play.jpg)

*앱 Pacenotes 단계: La Fauge 예제의 SS2를 따라 코드라이버 콜을 재생하는 화면. 다음 콜은 카드로, 아래는 고도 그래프.
지도 © OpenStreetMap contributors. 더 보기: [Screenshots](https://github.com/icq4ever/ACRMapGenerator/wiki/Screenshots).*

```
공개 데이터 (LiDAR, OSM) ──► 생성기 ──► Stage IR ──► 빌더 ──► ACR 스테이지 모드 ──► 다른 스테이지 모드와 함께 설치
                             (src/)                  (builder/)
```

이 저장소 하나로 실제 도로를 게임 안까지 가져갑니다. **생성기**(`src/`, Python)는 공개 데이터로 도로 형상,
차가 달리는 물리 지면, 게이트, 계측 지점, 원경 지형을 만들어 **Stage IR**로 내보냅니다. **빌더**(`builder/`)는 이 IR을
메뉴 항목이 있는 ACR 스테이지 모드로 빌드하고, 다른 스테이지 모드와 함께 설치합니다. 빌더는 cherrymcgerry의
[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages)를 포크한 것으로, git subtree로 들어 있습니다
([ACR로 빌드하기](#acr로-빌드하기) 참고).

생성기는 공개 데이터만 사용하며, 게임 파일은 읽지도 쓰지도 않습니다. 빌더는 본인 PC에서 본인이 가진 게임으로 실행됩니다.
이 저장소에는 게임 파일이 들어 있지 않습니다.

> 초기 단계입니다. 스테이지 하나(코르시카 Muracciole – Noceta, 16.5 km)를 만들어 게임에서 달려 보았습니다.
> 화면 디테일(지면 텍스처, 나무, 건물)은 아직 없습니다.

이 프로젝트는 AI 코딩 도구를 활용해 개발하며, 모든 변경은 관리자가 검토합니다.

## 준비물

- [uv](https://docs.astral.sh/uv/): 처음 실행할 때 Python 3.12와 필요한 패키지를 설치합니다.
- 앱은 Windows와 Linux에서 돌아갑니다(Linux에서는 `--extra gui`가 Qt WebEngine을 설치합니다. Drive의 코드라이버
  음성용 Piper도 함께 설치합니다. 목소리는 `uv run --extra gui acr-map-generator tts-voice`로 받습니다).
- ACR로 빌드하려면(빌더): Windows, 본인이 가진 Assetto Corsa Rally, [.NET 10 SDK](https://dotnet.microsoft.com/),
  [PowerShell 7](https://github.com/PowerShell/PowerShell), [Rust](https://rustup.rs/)(retoc과 매핑 도구용), git.
  빌더의 작업 폴더는 게임과 같은 드라이브에 있어야 합니다(아래 참고).
- Windows에서는 `setup-windows.cmd`가 위의 모든 것(그리고 curl, Rust가 링크에 쓰는 Visual Studio C++ Build Tools)을
  확인하고, 없는 것을 공식 배포처에서 받아 SHA-256이나 서명을 확인한 뒤 설치합니다. `setup-windows.cmd -Check`는
  확인만 하고, `-Skip buildtools,rust`는 그 둘을 건너뜁니다. 스크립트는
  [scripts/setup-windows.ps1](scripts/setup-windows.ps1)이며 Windows에 들어 있는 Windows PowerShell에서 돌아갑니다.

## 빠른 시작

```
uv run acr-map-generator import-route --all rally.kml   # KML/KMZ/GPX/GeoJSON 경로 파일로 스테이지 파일 만들기
#   또는 예제를 프로젝트 폴더에 복사 (examples/README.md), 또는: new <id> (템플릿으로 스테이지 파일 만들기)
uv run acr-map-generator list                     # 전체 스테이지, id는 <로케이션>_<스테이지> (예: rally_ss1)
uv run acr-map-generator validate rally_ss1       # 스테이지 파일 검사 (TODO가 있으면 채우기: docs/stage-format.md)
uv run acr-map-generator build rally_ss1          # 데이터를 받고 모든 단계 실행
uv run acr-map-generator status rally_ss1         # 무엇이 만들어졌고 무엇이 오래됐는지
```

내 스테이지는 프로젝트 폴더(기본: 내 사용자 폴더의 `ACR Map Generator\Projects`)에 로케이션마다 프로젝트 하나로 둡니다.
소스 폴더 밖이라 내 것으로 남습니다: [docs/projects.md](docs/projects.md).

### 앱

명령줄 대신 창으로 쓸 수도 있습니다(개발 중): `uv run --extra gui acr-map-generator-gui [프로젝트]`.
프로젝트 하나, 곧 로케이션 하나의 모든 스테이지를 다섯 단계로 다룹니다(써 보려면 프랑스의 세 스테이지가 든 프로젝트
`examples/la_fauge/`, [examples/](examples/README.md) 참고).

1. **경로.** 새 프로젝트를 빈 것으로 만들거나(지도에서 장소를 찾고(Ctrl+F) 로케이션을 우클릭해 New stage로 지도에 그립니다. 클릭한 점을 도로를
   따라 잇습니다) 경로 파일(KML, KMZ, GPX, GeoJSON)에서 만들거나, 프로젝트를 엽니다. OpenStreetMap이나 항공·위성사진(프랑스는 IGN, 몇몇 나라는 그 나라 것, 그 밖은 Sentinel-2) 위에서 출발,
   구간, 도착, 정지 지점과 노면 변화, 사이드로드를 정합니다. Save(Ctrl+S)는 스테이지마다 경로를 프로젝트에
   저장하고(`<스테이지>/<스테이지>.route.geojson`), Pacenotes 단계에서 고친 콜도 같이 저장합니다. 프로젝트를 만든 경로 파일은
   읽기만 합니다. Fetch는 스테이지마다 선 주변의 데이터(지형, OSM 도로, 나무 높이, 포인트클라우드, 항공사진)를 받고, 그
   위에서 선을 잽니다: LiDAR 제안과 확인할 구간이 목록으로 나오고, LiDAR 보기가 지도에 켜집니다. 도로 가장자리(폭)는
   항공사진에서 도로가 보이면 거기서, 아니면 지형에서 잡고, W로 보면서 양쪽을 손으로 고칠 수 있습니다(점을 끌면 부드러운 곡선, Save로 저장). 데이터는 아직 없거나
   선이 10 m 넘게 옮겨진 곳만 받습니다(지도에 빨간 점선). 그 위에서 선을 다듬습니다(L): 손으로 옮긴 점은 부드러운
   곡선으로 이어집니다. Export KML은 로케이션의 모든
   스테이지(선과 지점, 사이드로드 제외)를 KML 하나로 씁니다(Google Earth, My Maps로 공유). 그 파일로 새 프로젝트를 만들면
   다시 프로젝트가 됩니다.
2. **페이스노트.** (Fetch로 잰) 중심선에서 계산한 콜을 지도와 고도 타임라인에서 봅니다. 콜을 바꾸고, 더하고, 지우고,
   사람만 아는 말(caution, jump, over crest)을 붙이거나 말만 있는 콜을 넣을 수 있습니다. 이름을 붙여 저장하면 Build 때
   Stage IR에 들어갑니다. 3D와 Drive는 Stage IR이 없거나 선이 바뀌었으면 먼저 빌드합니다(물어본 뒤, 30초쯤).
3. **메뉴** (준비 중).
4. **빌드.** 스테이지 파일을 쓰고 스테이지별로 진행 상황을 보며 빌드합니다. Update는 낡은 단계만 다시 돌립니다.
   LiDAR 지형, 포인트클라우드, 식생 높이, 노면, Stage IR을 지도에서 보고, 3D 보기와 고도 그래프도 있습니다. 여기서도
   선을 다듬고 노면 태그를 옮길 수 있습니다.
5. **설치.** 각 스테이지의 Stage IR로 내장 빌더가 ACR 모드를 빌드해 다른 스테이지 모드 옆에 게임에 설치합니다
   (Install stage, Install all, Uninstall; 스테이지당 몇 분, 게임은 종료 상태). 빌더에 필요한 것(게임 폴더,
   PowerShell 7, .NET 10 SDK, retoc과 acr-mappings, 게임 빌드의 매핑, 게임에서 추출한 호스트 레벨)을 보여 주고
   마지막 두 가지는 앱이 직접 만듭니다. 게임 폴더와 빌더 작업 폴더(게임과 같은 드라이브)는 Settings에서 고릅니다.
   스테이지마다 미설치, 설치됨, 오래됨(그 뒤 Stage IR을 다시 빌드함)을 표시합니다. 게임 메뉴에서는 프로젝트
   이름 아래에, 그 스테이지 자리의 해로 나옵니다.

Pacenotes 단계의 Drive는 앞쪽 콜을 보여 주고 코드라이버가 읽어 주며 스테이지를 3D로 달립니다. 목소리는
Windows 음성(Linux에서는 `tts-voice`로 받은 [Piper](https://github.com/OHF-Voice/piper1-gpl) 목소리)이나, 설치된 게임에서 뽑아낸 게임 코드라이버입니다(.NET SDK 필요, 녹음은 본인 PC의 앱 데이터 폴더 `codriver/`에만 남습니다).

```
uv run acr-map-generator codriver-voice            # 영어 코드라이버; --list로 뱅크의 모든 목소리 보기
uv run --extra gui acr-map-generator tts-voice     # Linux: 영국 영어 Piper 목소리(northern English male); --list로 영어 목소리 보기
```

`build`는 바뀐 부분만 다시 실행합니다. 경유 지점을 고치면 경로부터 그 뒤 단계가 다시 만들어지고,
노면 구간을 고치면 노면 단계와 내보내기 단계가 다시 실행됩니다.

결과는 앱의 3D 보기(Build 단계)와 Drive(Pacenotes 단계)에서 게임이 받는 그대로의 Stage IR로 볼 수 있습니다: 지면, 먼 지형,
그 위의 항공사진, 중심선과 게이트. 메시를 자세히 보려면 빌드가
스테이지 패키지도 만들게 할 수 있습니다(선택: 스테이지 파일에 `[export.package]`와 `id`를 넣기). 이 패키지는
[Blender](https://www.blender.org/)에서 열리며, 차 시점으로 스테이지를 따라가는 카메라가 들어 있습니다(Space로 재생).

```
blender --python scripts/blender_view_package.py -- <project>/<stage>/build/package/<package id>
```

## ACR로 빌드하기

`builder/`는 본인 PC에서 본인이 가진 게임을 사용해 Stage IR을 ACR 스테이지 모드로 빌드합니다. cherrymcgerry의
[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages)(MIT OR Apache-2.0)를 제 포크
[icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages)에서 가져온 것입니다. 포크는 DR2 데이터 없이
Stage IR에서 빌드하기, IR로 메뉴 등록, 페이스노트, 다른 스테이지 모드와 함께 설치하기를 추가했습니다.
라이선스 파일과 고지문은 `builder/` 안에 있습니다.

처음 한 번 준비할 것([builder/docs/ir-stages.md](builder/docs/ir-stages.md#one-time-setup)에 자세히): 빌더는 게임 파일을
하드 링크로 재사용하므로 작업 폴더가 **게임과 같은 드라이브**에 있어야 합니다. 그 드라이브의 폴더를 `ACRXS_WORK`로
지정하고, 그 안에 retoc, 매핑 도구, 설치된 게임 빌드의 usmap을 만들어 둡니다.

```powershell
$env:ACR_GAME_DIR = '<ACR 폴더>'
$env:ACRXS_WORK   = '<게임 드라이브의 폴더>'
$env:ACR_USMAP    = "$env:ACRXS_WORK\mappings\<build>.usmap"
cd builder
pwsh -File scripts\gen-ir-spec.ps1 -Ir ..\out\<location>\stage_ir\<id> -Id <AcrId> -ContentRoot AcrMg   # IR에서 spec 만들기
pwsh -File mods\additive\build.ps1 -Stages $env:ACRXS_WORK\acr\specs-ir -Prefix zz_acrmg -Verify      # 빌드
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg                                             # 설치 (게임 종료 상태)
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg -Check                                      # 설치가 최신인지 확인
```

이 도구로 만든 스테이지는 `/Game/AcrMg` 아래 `zz_acrmg_*` 파일로 만들어집니다. 메뉴의 스테이지 이름, 지역, 국기, 노면,
길이, 로고, 경로·고도 그림은 IR의 `stage.json`에서 가져옵니다. 설치할 때는 이미 설치된 다른 스테이지 모드(Sando,
Thiérache 등)의 메뉴 표 위에 ACRMG의 표를 쌓습니다. 다른 스테이지 모드를 설치, 업데이트, 삭제했거나 게임이 업데이트되면
설치를 다시 실행하세요.

- **오프라인 전용.** 빌드한 스테이지는 오프라인 싱글 플레이용입니다. 온라인이나 리더보드 모드에서는 쓰지 마세요.
- **상표가 있는 로고는 로컬에만.** 대회나 연맹 마크가 들어간 로고는 git에 올라가지 않는 `local/` 폴더에 두고,
  저장소에는 넣지 않습니다([docs/menu-images.md](docs/menu-images.md)).

더 보기: [builder/docs/ir-stages.md](builder/docs/ir-stages.md) (준비, spec 옵션, 빌드, 설치),
[builder/docs/other-mods.md](builder/docs/other-mods.md) (다른 스테이지 모드와 함께 쓰기),
[builder/docs/stage-ir.md](builder/docs/stage-ir.md#irs-from-other-producers-no-dr2-data) (IR 규약, "IRs from other
producers"), [docs/stage-ir.md](docs/stage-ir.md#building-with-acr-extrastages).

## 파일은 어디에

로케이션 하나에 관한 것은 모두 그 프로젝트 폴더에 있고([docs/projects.md](docs/projects.md)), git에는 올라가지
않습니다.

| 경로 | 무엇 | |
|---|---|---|
| `<로케이션>.acrmg`, `<스테이지>/<스테이지>.route.geojson`, `<스테이지>/<스테이지>.toml` | **내가 만드는 것**: 프로젝트 파일, 스테이지마다 경로와 스테이지 파일, 콜 수정 | 작음. 보관하고 공유하는 것 |
| `<스테이지>/stage_ir/<IR id>/` | **결과물**: 스테이지마다 빌더에 넘길 **Stage IR** (`stage.json`, `collision.glb`, `render/`) | 스테이지당 약 60 MB. 빌드로 다시 만들 수 있음 |
| `<스테이지>/build/` | **캐시**: 빌드가 받고 계산하는 중간 자료 | 스테이지당 수백 MB. 지워도 되지만 다시 받아야 함 |

`<스테이지>/build/` 안:

| 경로 | 내용 |
|---|---|
| `package/<id>/` | 스테이지 패키지: 타일별 지형 glb, 주행 경로, 메타데이터, 메뉴 이미지 (선택, Blender 뷰어용) |
| `centreline/centreline.geojson` | 3D 도로 중심선: OSM 경로를 부드럽게 한 선과 손으로 그린 구간, 높이·폭·좌우 기울기·다리는 LiDAR에서, LiDAR가 찾은 노반은 제안선으로 |
| `terrain*/`, `roads/`, `route/` | 내려받은 데이터와 중간 결과 |
| `manifest.json` | 각 데이터의 출처, 라이선스, 빌드 상태 |

## 데이터 출처와 표기

| 데이터 | 출처 | 라이선스 |
|---|---|---|
| 지형 (0.5–25 m) | IGN LiDAR HD (프랑스, 코르시카 포함) | Etalab Licence Ouverte 2.0 |
| Wales 지형과 식생 높이 (1 m) | Welsh Government LiDAR 2020-2023 (DataMapWales) | Open Government Licence v3.0 |
| 에스토니아 지형, 식생 높이, 노면 (1 m) | Maa- ja Ruumiamet 고도 모델 (DTM, nDSM)과 분류된 LiDAR 포인트클라우드 (지오포털) | 기관의 공개 데이터 라이선스 (상업 사용 가능, 출처와 날짜 표기) |
| Catalonia 지형 (50 cm) | ICGC LiDAR terrain model 2021-2023 | CC BY 4.0 |
| 그 밖의 지형 (30 m, 지표면 모델) | Copernicus DEM GLO-30 (AWS) | Copernicus WorldDEM-30 라이선스 ([licensing](docs/licensing.md) 참고) |
| 노면 영역, 사이드로드 (~34 점/m²) | IGN LiDAR HD 분류 포인트클라우드 | Etalab Licence Ouverte 2.0 |
| 식생 높이 (50 cm) | IGN LiDAR HD 수관 높이 모델 (MNH) | Etalab Licence Ouverte 2.0 |
| 도로 (경로 찾기에만 사용) | OpenStreetMap (Overpass API) | ODbL |
| 지면 색 (20 cm) | IGN BD ORTHO 항공사진 | Etalab Licence Ouverte 2.0 |
| 지면 색, 지도 배경 (10–50 cm, 스위스, 오스트리아, 스페인, 체코, 에스토니아, 미국, 일본, 퀘벡) | 각 나라의 항공사진 ([docs/data-sources.md](docs/data-sources.md#aerial-imagery)) | 각자의 라이선스 (상업 사용 가능, 출처 표기) |
| 지면 색, 지도 배경 (10 m, 그 밖) | Copernicus Sentinel-2 위성사진 (AWS의 Earth Search) | Copernicus Sentinel 데이터 (상업 사용 가능, 출처 표기) |

이 도구로 만든 결과물에는 출처를 표기해 주세요: **© IGN – LiDAR HD (Etalab 2.0)**,
**© IGN – BD ORTHO (Etalab 2.0)**, 다른 나라 항공사진의 표기 또는 **Contains modified Copernicus Sentinel data** (imagery 단계를 실행한 경우, 쓰인 쪽), **© OpenStreetMap contributors (ODbL)**.
스테이지별 표기 문구는 `manifest.json`에 정리됩니다.
배포되는 도로 형상은 LiDAR에서 측정한 것이고, OSM은 경로를 찾는 데만 씁니다.

**도구 표기도 부탁드립니다.** 내보낸 결과물에는 데이터 출처 옆에 도구 표기("Made with ACR Map Generator",
ACR 로케이션 정보창에 표시)가 들어갑니다. 이 도구로 만든 스테이지를 배포할 때는 이 문구를 남겨 두거나,
릴리스 노트에 ACR Map Generator와 이 저장소 링크를 적어 주세요. 코드 라이선스상 의무는 아니고 요청입니다.

## 문서

기술 문서는 영어로 작성되어 있습니다.

- [docs/architecture.md](docs/architecture.md): 코드 구조, 파이프라인, 데이터 출처 추가 방법, 스테이지 파일, 개발 규칙
- [docs/projects.md](docs/projects.md): 프로젝트, 프로젝트 폴더, 경로 파일, 다른 PC로 옮기기, 예전 작업 옮겨 오기
- [docs/stage-format.md](docs/stage-format.md): 스테이지 파일(`acrmg/stage`), ACR 테이블 구조를 따름
- [docs/route-import.md](docs/route-import.md): GPX / KML / KMZ / GeoJSON 파일로 경로, 타이밍, 노면 가져오기
- [docs/how-it-works.md](docs/how-it-works.md): 중심선, 도로 폭과 단면, 다리, 지형 메시, 원경
- [docs/stage-ir.md](docs/stage-ir.md): Stage IR 내보내기와 acr-extrastages로 빌드하는 방법
- [docs/stage_package.md](docs/stage_package.md): 스테이지 패키지 형식
- [docs/data-sources.md](docs/data-sources.md): 공개 LiDAR 조사와 데이터 관련 결정
- [docs/roadmap.md](docs/roadmap.md): 진행 상황과 다음 계획
- [docs/menu-images.md](docs/menu-images.md): 메뉴 로고, 타일, 스테이지 그림 (규격, 위치, 권리)
- [docs/licensing.md](docs/licensing.md): 이 저장소, 원본 데이터, 만들어진 스테이지의 라이선스
- [CONTRIBUTING.md](CONTRIBUTING.md): 스테이지, 데이터 출처, 코드 기여 방법
- [CHANGELOG.md](CHANGELOG.md), [SECURITY.md](SECURITY.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## 주의사항

- **비공식 도구입니다.** 팬이 만든 도구이며, Kunos Simulazioni, Supernova Games, 505 Games, FIA/WRC,
  어떤 랠리 주최 측과도 관계가 없고 승인받지 않았습니다. Assetto Corsa Rally와 대회 이름은 각 소유자의 상표입니다.
  스테이지 파일은 대회 이름을 사실 참고로만 언급합니다.
- **실제 도로에서 쓰지 마세요.** 스테이지는 공개 데이터로 실제 도로를 근사한 것이라 부정확할 수 있습니다.
  길 안내용으로 쓰지 마세요. 이 도로들은 대회 기간이 아니면 일반 차량이 다니는 공공 도로이니 현지 법규를 지켜 주세요.
- **게임 모드는 본인 책임입니다.** 스테이지를 빌드하고 설치할 때는 본인이 가진 게임을 사용합니다. 게임 업데이트 후
  모드가 동작하지 않을 수 있고, 모드를 공유해도 되는지는 게임 약관을 따릅니다. 설치 전에 백업하세요.
- **오프라인·싱글플레이 전용입니다.** 모드 스테이지를 설치한 상태에서는 온라인, 순위표, 경쟁 모드에 들어가지 마세요.
- **데이터 서비스를 배려해 주세요.** IGN Géoplateforme와 Overpass API는 무료 공공 서비스입니다. 파이프라인은 받은 데이터를
  모두 저장해 두니, 강제로 다시 받거나 대량으로 일괄 실행하는 일은 피해 주세요.
- **보증하지 않습니다.** 이 소프트웨어는 "있는 그대로" 제공됩니다(라이선스 참고).

## 후원

후원도 가능합니다. 개발에 큰 힘이 됩니다.

- [GitHub Sponsors](https://github.com/sponsors/icq4ever)
- 카카오페이: <br/>
<img src="assets/kakaoDonation.jpg" alt="카카오페이" width="300">

## 라이선스

- 코드와 문서: MIT 또는 Apache-2.0 중 선택 ([LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE))
- 스테이지 정의(프로젝트 파일, 스테이지 파일과 경로, `examples/`): [CC BY-SA 4.0](locations/LICENSE)
- 이 도구로 만든 스테이지에는 원본 데이터의 라이선스도 함께 적용됩니다. [docs/licensing.md](docs/licensing.md)를 참고하세요.
