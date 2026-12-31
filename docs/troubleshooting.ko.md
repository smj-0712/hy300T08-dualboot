# 문제 해결

[English](troubleshooting.md) · [README](../README.ko.md)

칩이 살아 있으면 FEL 모드는 됩니다. eMMC가 어떤 상태여도 완전히 막히는 일은 없으니, README대로 eMMC를 다시 연결하고 `write`,
`switch linux`, `undo` 중 하나를 실행하면 됩니다.

## PC에서

**`sunxi-fel`이 아무것도 찾지 못합니다.** `lsusb`에 `1f3a:efe8`이 보여야 합니다. 없으면 A-to-A 케이블까지 모두 뽑아 전원을 완전히
끊으세요. 프로젝터는 USB로도 전원을 받습니다. 그다음 핀홀 안의 버튼을 누른 채 케이블과 전원을 다시 꽂으세요. `sunxi-fel`에는
`libusb-1.0-0`이 필요하고, T08 릴리스 페이지에 있는 것을 써야 합니다.

**`sunxi-fel uboot`는 되는데 7.3G 드라이브가 나타나지 않습니다.** `dmesg`에 `device not accepting address`가 되풀이되면 사이에 USB
2.0 허브를 넣고 FEL 모드부터 다시 하세요. 프로젝터의 전원은 꽂아 두세요.

**스크립트가 `is in use by another program`이라고 합니다.** 데스크톱이 프로젝터의 파티션을 마운트했습니다. 마운트만 해제하고 드라이브를 꺼내지는 마세요.

**`backup`이 `does not have the Linux-only layout`이라고 합니다.** T08 이미지의 배치만 받고, 이미 듀얼부팅인 프로젝터는 받지 않습니다.
`~/t08-dual/backup`에 있는 예전 백업은 계속 쓸 수 있습니다.

**`write`가 `The secure storage ... is not the one of the backup`이라고 합니다.** 다른 프로젝터이거나, 백업한 뒤에 안드로이드가 보안 저장 영역을 바꾼
것입니다. 같은 프로젝터가 확실할 때만 `--same-device`를 붙이세요.

**`write`가 중간에 끊겼습니다.** 지금은 프로젝터가 아무것도 켜지 못할 수 있습니다. FEL 모드로 eMMC를 연결하고 `write`를 다시
실행하세요. `build`는 다시 하지 않아도 됩니다.

## 프로젝터에서

**전원을 꽂아도 아무 일도 일어나지 않습니다.** 정상입니다. 전원 버튼을 누르세요.

**안드로이드 대신 곧바로 리눅스로 돌아오거나, 안드로이드가 켜지다 멈춥니다.** 자동으로 돌아오는 기능을 끄고 다시 해 보세요.

```bash
h713-os auto off
h713-os android
```

이렇게 해서 안드로이드가 켜지면 리눅스로 돌아올 때는 Linux 앱이나 [`to-linux.sh`](../projector/to-linux.sh)를 씁니다. `h713-os auto on`으로 다시 켤
수 있습니다.

**다시 시작했는데 또 안드로이드가 켜집니다.** 설정이 안드로이드이면(Dual boot 앱, `h713-os status`에 `after Android : Android`) 정상입니다.
Linux 앱을 열거나 리눅스로 바꾸세요. `h713-os android --stay`나 `h713-os auto off`를 쓴 뒤에도 정상이고, Linux 앱이나 `to-linux.sh`로
돌아옵니다. 둘 다 아니라면 한 번 더 다시 시작해 보세요. 그래도 안 되면 PC에서 `switch linux`를 쓰세요.

**설정이 안드로이드인데 안드로이드가 켜지지 않습니다.** 리눅스로 자동으로 돌아오지 않습니다. eMMC를 연결하고 1.6 이상의 스크립트로
`sudo python3 t08dual.py switch linux`를 실행하세요. 설정도 리눅스로 되돌립니다.

**리눅스에 다녀오면 설정이 풀립니다.** 리눅스의 `h713-os`가 앱보다 옛 버전입니다. [`projector/h713-os`](../projector/h713-os)로
바꾸세요.

**앱에 부트로더 보관본이 손상됐다고 나옵니다.** 이때는 아무것도 쓰지 않습니다. 리눅스에서 `h713-os status`로 확인하세요. 고치려면
eMMC를 연결하고 `write`를 다시 실행합니다. 그러면 안드로이드는 비워지고 리눅스는 백업 때로 돌아갑니다.

**`adb install`이 `INSTALL_FAILED_UPDATE_INCOMPATIBLE`이라고 합니다.** 설치된 앱이 다른 키로 서명됐습니다.
`adb uninstall com.smj0712.hy300t08.dualboot`(Linux 앱은 `...dualboot.linux`)로 지우고 다시 설치하세요.

**`to-linux.sh`가 `write refused`라고 합니다.** 안드로이드가 ADB 셸에서 eMMC에 쓰는 것을 막은 것입니다. 바뀐 것은 없으니 PC에서
`switch linux`를 쓰세요.

**Linux 앱이나 `to-linux.sh`를 쓴 뒤 화면이 계속 어둡습니다.** 전원 버튼을 한 번 누르세요. 리눅스 부트로더는 이것이 재시작이었는지 알 수
없어서 버튼을 기다립니다.

**리눅스 로그에 `Timed out waiting for device ... hy310-keys`가 나옵니다.** 정상입니다. 듀얼부팅에는 그 파티션이 없어서 리눅스가
eMMC에서 직접 HDCP 키를 찾습니다.

**안드로이드 다음에 리눅스가 켜질 때 더 오래 걸립니다.** 순정 부트로더가 먼저 돌고 넘겨주기 때문입니다. 측정했을 때 약 7초였습니다.

## 시리얼 콘솔

UART는 115200 baud이고 두 부트 체인이 모두 나옵니다. 어디까지 왔는지는 이 줄들로 알 수 있습니다.

| 줄 | 뜻 |
|---|---|
| `gate: warm start (GP5 52554e31), booting` | 리눅스가 기다리지 않고 켜짐 |
| `gate: waiting for power key` | 리눅스가 전원 버튼을 기다림 |
| `MMC write: dev # 2, block # 16, count 64` | 순정 U-Boot가 리눅스로 되돌리는 중 |
| `[SCP] :sunxi-arisc driver v1.10 is starting`이 마지막 줄 | 순정 대기 상태. 전원 버튼을 기다림 |

리눅스 U-Boot 프롬프트에서 `run fel`을 치면 FEL 모드로 들어갑니다. `run android`는 안드로이드를 켜는 명령이고 전원 버튼을 한 번
눌러야 할 수도 있는데, 아직 아무도 해 보지 않았습니다.
