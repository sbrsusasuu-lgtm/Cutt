[app]
title = GiftClaim
package.name = giftclaim
package.domain = org.giftclaim
source.dir = .
source.include_exts = py,png,jpg,kv,json
version = 1.0.0
requirements = python3,kivy==2.3.1,requests,urllib3,certifi,idna,charset-normalizer,plyer
orientation = portrait
fullscreen = 0
android.permissions = INTERNET
android.api = 33
android.minapi = 24
# NDK r28 enables 16 KB ELF segment alignment by default.
android.ndk = 28c
# CI preinstalls platform-tools, API 33, and stable build-tools 35.0.0.
android.skip_update = True
# Pin Python 3.11 and SDL2 recipes that support NDK r28.
p4a.branch = develop
p4a.commit = 2ebea90d9d7e965ef0754466abd185a41ab298aa
android.archs = arm64-v8a
android.allow_backup = True
android.enable_bundle = False
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
