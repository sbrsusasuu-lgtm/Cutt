[app]
title = GiftClaim
package.name = giftclaim
package.domain = org.giftclaim
source.dir = .
source.include_exts = py,png,jpg,kv,json
version = 1.0.0
requirements = python3,kivy==2.3.0,requests,urllib3,certifi,idna,charset-normalizer,plyer
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 33
android.minapi = 24
# NDK r28 enables 16 KB ELF segment alignment by default.
android.ndk = 28c
# CI preinstalls platform-tools, API 33, and stable build-tools 35.0.0.
android.skip_update = True
# Keep Python 3.11.5 for compatibility with Kivy 2.3.0.
p4a.branch = v2024.01.21
p4a.commit = 957a3e5f8c270f7aa648ba185e5a68c1077a798d
android.archs = arm64-v8a
android.allow_backup = True
android.enable_bundle = False
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
