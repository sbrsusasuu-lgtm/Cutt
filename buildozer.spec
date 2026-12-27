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
android.ndk = 25b
# CI preinstalls platform-tools, API 33, and stable build-tools 35.0.0.
android.skip_update = True
android.archs = arm64-v8a
android.allow_backup = True
android.enable_bundle = False
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
