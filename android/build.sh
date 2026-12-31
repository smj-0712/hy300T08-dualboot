#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Copyright (C) 2026 smj-0712
# Builds the two Android apps: android/build/hy300t08-linux.apk and hy300t08-dualboot.apk
#
#   bash android/build.sh [KEY.p12]
#
# Needs on Debian or Ubuntu: apt install aapt apksigner zipalign dalvik-exchange libandroid-23-java default-jdk-headless
# Android installs an update only if it has the same signature. Without KEY.p12 the script makes one in android/key.p12;
# keep that file, and keep it to yourself.
set -euo pipefail
key=$(realpath -m "${1:-$(dirname "$0")/key.p12}")
cd "$(dirname "$0")"
jar=/usr/lib/android-sdk/platforms/android-23/android.jar
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir -p build

[ -f "$key" ] || keytool -genkeypair -keystore "$key" -storetype PKCS12 -storepass android -alias dualboot \
	-keyalg RSA -keysize 2048 -validity 10000 -dname "CN=hy300T08-dualboot"

for app in linux dualboot; do
	w=$work/$app
	mkdir -p "$w/gen" "$w/classes"
	aapt package -m -J "$w/gen" -S $app/res -M $app/AndroidManifest.xml -I "$jar" -F "$w/app.apk"
	javac -nowarn -Xlint:all,-options -Werror -encoding UTF-8 -source 8 -target 8 -bootclasspath "$jar" -d "$w/classes" \
		$(find shared/src $app/src "$w/gen" -name '*.java')
	dalvik-exchange --dex --output="$w/classes.dex" "$w/classes"
	(cd "$w" && aapt add app.apk classes.dex >/dev/null)
	zipalign -f 4 "$w/app.apk" "$w/aligned.apk"
	apksigner sign --ks "$key" --ks-pass pass:android --min-sdk-version 21 --v4-signing-enabled false \
		--out build/hy300t08-$app.apk "$w/aligned.apk"
	ls -l build/hy300t08-$app.apk
done
