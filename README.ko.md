# hy300T08-dualboot

[English](README.md)

HY300 T08 프로젝터(Allwinner H713)의 내장 eMMC에 순정 안드로이드와 메인라인 리눅스를 함께 넣습니다. 명령 하나나 런처 항목으로
서로 넘어갑니다. PC는 설치할 때만 필요합니다.

> [!WARNING]
> 설치하면 부트로더를 포함해 eMMC 전체를 다시 씁니다. 지금까지 돌려 본 프로젝터는 한 대뿐입니다. 순정 eMMC 전체 덤프가 없으면
> 안드로이드로 되돌릴 방법이 없습니다.

| 사용자가 | 프로젝터는 |
|---|---|
| 리눅스 런처에서 **Android**를 고르거나 `h713-os android` 실행 | 안드로이드로 재시작 |
| 안드로이드를 다시 시작 | 리눅스가 켜짐 |
| 안드로이드를 끔 | 꺼짐. 다음에 켜면 리눅스 |
| 리눅스를 다시 시작하거나 껐다 켬 | 리눅스가 켜짐 |

## 어떤 프로젝터에서 되나

다음 하드웨어와 펌웨어 조합 하나에 맞춰 만들었습니다.

- 기판에 `HY300_T08_QZ713_V3`이라고 적힌 HY300, 1280x720, DDR3 1 GB 640 MHz
- eMMC 15,269,888 섹터 (전체 덤프 크기 7,818,182,656 바이트)
- 순정 안드로이드 11, 2024년 7월 22일 빌드, 파티션 25개
- [allwinner-h713-linux](https://github.com/well0nez/allwinner-h713-linux)에서 `hy300-t08`의 `unit202311`이라고 부르는 것

`t08dual.py check`가 덤프의 크기, 파티션 표, 부트로더, 환경변수를 살펴보고 하나라도 다르면 멈춥니다. 다른 H713 프로젝터와 eMMC가
더 작은 T08은 거부합니다.

## 준비물

- allwinner-h713-linux의 리눅스를 설치해서 잘 켜지는 프로젝터:
  [T08용 이미지](https://github.com/well0nez/allwinner-h713-linux/releases/tag/hy300-t08-test1)
- 같은 페이지의 `sunxi-fel`과 `u-boot-installer.bin`. 리눅스 배포판에 들어 있는 `sunxi-fel`은 이 칩을 모릅니다.
- `emmc-full.img`: 리눅스를 설치하기 전에 뜬 순정 eMMC 전체 덤프. 아직 안드로이드가 들어 있다면 ADB로 뜰 수 있고, 이 펌웨어에서는
  루트가 필요 없습니다: `adb exec-out "cat /dev/block/mmcblk0" > emmc-full.img` (리눅스에서. Windows PowerShell에서는 파일이
  망가집니다). 크기가 정확히 7,818,182,656 바이트여야 합니다.
- 루트 권한이 있고 덤프를 포함해 약 18 GB의 공간이 있는 리눅스 PC. 데비안 12, 우분투 24.04 이상이면 필요한 버전(Python 3.7,
  e2fsprogs 1.47)이 맞습니다: `sudo apt install e2fsprogs f2fs-tools`
- USB A-to-A 케이블. PC가 프로젝터를 바로 인식하지 못하면 사이에 USB 2.0 허브. 이 프로젝터는 허브가 필요했습니다.

## 설치

리눅스의 파일과 설정은 그대로 남습니다. 안드로이드는 공장 초기화한 것처럼 빈 상태로 시작합니다.

**1. eMMC를 PC에 연결합니다.** 프로젝터를 FEL 모드로 켭니다. 핀홀 안의 버튼을 누른 채 A-to-A 케이블과 전원을 꽂거나, 케이블을 꽂아
두고 프로젝터의 리눅스에서 `h713-fel --yes`를 실행하면 됩니다. 그다음 PC에서:

```bash
sudo ./sunxi-fel ver                              # AWUSBFEX soc=00001860(H713) ...
sudo ./sunxi-fel uboot ./u-boot-installer.bin     # 몇 초 뒤 lsblk에 7.3G 드라이브가 보입니다
```

데스크톱이 그 드라이브의 파티션을 자동으로 마운트했다면 마운트를 해제하세요.

**2. 백업하고, 조립하고, 씁니다.**

```bash
git clone https://github.com/smj-0712/hy300T08-dualboot.git
cd hy300T08-dualboot
sudo python3 t08dual.py check --stock ~/emmc-full.img   # 맞는 펌웨어인지 검사
sudo python3 t08dual.py backup                          # 리눅스를 PC로 복사, 약 3분
sudo python3 t08dual.py build --stock ~/emmc-full.img   # PC에서 모두 준비, 약 5분
sudo python3 t08dual.py write                           # YES를 입력해야 시작, 약 30분
```

**3. 켭니다.** 케이블과 전원을 모두 뽑고, 전원만 다시 꽂은 뒤 전원 버튼을 누릅니다. 리눅스가 켜집니다.

설명대로 되지 않으면 [문제 해결](docs/troubleshooting.ko.md)을 보세요.

## 사용법

리눅스 런처에서 **Android**를 고르면 묻지 않고 바로 재시작합니다. 명령으로도 할 수 있습니다.

```
h713-os status            다음에 무엇이 켜지는지, 보관한 부트로더가 정상인지
h713-os android           안드로이드로 재시작. 그다음에 켜면 리눅스
h713-os android --stay    안드로이드로 재시작하고 계속 안드로이드
h713-os linux             다음에 리눅스 ("android"를 취소)
h713-os auto off|on       리눅스로 자동으로 돌아오는 기능 끄기/켜기
```

안드로이드에서는 다시 시작하면 됩니다. `--stay`나 `auto off`를 쓴 뒤에는 다시 시작해도 돌아오지 않으므로 안드로이드에서
[`to-linux.sh`](projector/to-linux.sh)를 실행합니다.

```bash
adb push projector/to-linux.sh /data/local/tmp/
adb shell sh /data/local/tmp/to-linux.sh
```

이 스크립트는 ADB 셸에서 eMMC에 쓸 수 있어야 동작합니다. 이 안드로이드가 허용하는지는 아직 해 보지 않았습니다. 안 되면 아래에
나오는 `switch linux`를 PC에서 실행해 돌아옵니다.

## 복구와 되돌리기

설치 1단계처럼 eMMC를 PC에 연결합니다. FEL 모드는 칩에 들어 있어서 eMMC가 어떤 상태든 됩니다.

| 원하는 것 | 명령 |
|---|---|
| 안드로이드에서 빠져나올 수 없어서 다음에 리눅스를 켜고 싶음 | `sudo python3 t08dual.py switch linux` |
| `backup`을 실행했을 때의 리눅스 단독 상태 | `sudo python3 t08dual.py undo` |
| 덤프에 있는 그대로의 안드로이드 단독 상태 | allwinner-h713-linux의 `h713-install restore emmc-full.img` |

## 알아 둘 점

- 안드로이드 시스템 업데이트를 설치하지 말고, 듀얼부팅 위에 `h713-install install`을 실행하지 마세요. 둘 다 듀얼부팅의 일부를
  덮어씁니다. 새 리눅스 이미지를 쓰려면 `undo`를 하고 이미지를 설치한 다음 `backup --force`, `build`, `write`를 다시 하세요.
- 안드로이드가 앱과 데이터에 쓸 수 있는 공간은 3991 MiB가 아니라 1815 MiB입니다. `build --root-mib N`으로 다르게 나눌 수 있고,
  기본값은 리눅스 2048 MiB(데이터가 더 많으면 더 크게)입니다. 나중에 바꾸려면 `build`와 `write`를 다시 해야 하는데, 그러면
  안드로이드는 비워지고 리눅스는 백업 때로 돌아갑니다.
- 안드로이드 설정의 공장 초기화는 해 보지 않았습니다. 재시작을 거치는데 재시작하면 리눅스로 가므로 아마 되지 않을 것입니다.
- T08 이미지를 그대로 쓰면 이 기판의 Wi-Fi가 켜지지 않습니다. 고친 내용은
  [풀 리퀘스트 31](https://github.com/well0nez/allwinner-h713-linux/pull/31)에 있습니다. Wi-Fi가 없으면 SSH도 안 되지만 런처
  항목은 쓸 수 있습니다.
- 덤프와 작업 폴더 `~/t08-dual`에는 프로젝터의 키, MAC 주소, 시리얼 번호가 들어 있습니다. 공유하지 마세요.

## 확인한 것

| 실제 프로젝터에서 (2026년 12월) | 모델에서만 ([`tests/`](tests)) |
|---|---|
| 설치. 쓴 내용을 모두 되읽어 비교 | 지금 부팅 방식에서 안드로이드 다시 시작 (이전 방식으로는 프로젝터에서 확인) |
| 리눅스와 안드로이드가 켜지고, 안드로이드 데이터가 남음 | `--stay`, `auto off`, `to-linux.sh` |
| `h713-os android` | `switch`, `undo` |
| 안드로이드를 끄면 꺼진 채로 있고, 다음에 켜면 리눅스 | 전원이 끊기거나 읽기·쓰기가 실패하는 경우 |

프로젝터에는 스크립트 1.0으로 설치한 뒤 지금의 부팅 방식을 따로 적용했습니다. 1.5 전체를 처음부터 돌린 것은 모델에서뿐입니다.
런처 항목은 프로젝터에 나타나는 것까지만 확인했고, 골라 보지는 않았습니다.

```bash
bash tests/run.sh             # 부팅 방식을 제조사 U-Boot 코드로 실행, 10초
sudo bash tests/run.sh all    # 설치 전체까지, 몇 분, 디스크 12 GB
```

배치, 안드로이드에서 돌아오는 방법, 중간에 실패했을 때 일어나는 일은 [작동 원리](docs/how-it-works.ko.md)에 있습니다.

## 도움받은 프로젝트

- [well0nez/allwinner-h713-linux](https://github.com/well0nez/allwinner-h713-linux): 이 프로젝터들의 리눅스, FEL 도구, 부팅
  과정에 대해 알려진 내용 대부분
- [cstenger/allwinner-h713-mainline](https://github.com/cstenger/allwinner-h713-mainline): 두 부트 체인을 모두 두고 첫
  32 KiB만 바꾸는 아이디어 (`tools/boot-switch.sh`)
- [dreamcmi/allwinner-uboot-2018](https://github.com/dreamcmi/allwinner-uboot-2018): 공개된 제조사 U-Boot 소스. 시험에 사용

이 저장소는 위 프로젝트들의 일부가 아닙니다. 듀얼부팅 문제는 그쪽이 아니라 여기에 알려 주세요.

## 라이선스

[GPL-2.0-only](LICENSE)
