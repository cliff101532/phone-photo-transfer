# 隨拍傳 Android App 0.1.0

## 0.1.2 新功能

已傳送照片可每頁 12 張分頁瀏覽，點選後開啟最長邊 1600 像素的預覽。預覽頁可確認刪除電腦副本，手機相簿原檔不變。後端將檔案移到 `data/trash/<id>/` 並隱藏接收紀錄；保留可救回的原檔與 metadata，沒有自動清空或手機還原功能。此功能需要新版電腦後端。

原生 Android Java App，直接呼叫現有 FastAPI；沒有 WebView。最低 Android 8.0（API 26），target API 35。APK 為側載測試版本，不代表已符合目前 Google Play 上架政策。

## 安裝與使用

手機開啟原有接收頁，點選「下載 Android App」→ 下載並開啟 APK → 依 Android 指示允許瀏覽器安裝這個檔案。安裝後打開「隨拍傳」，掃描電腦配對碼。也可使用完整配對連結貼上配對。相機權限只在拍照或掃碼時請求，不要求整個相簿／檔案系統讀取權限。

## 架構

- `MainActivity.java`：原生操作介面、系統相機及文件選取器、序列上傳佇列、進度與接收紀錄。
- `ScanActivity.java`：Camera2 預覽＋ZXing 本機 QR 解碼，不需要 Google Play Services。
- `Pairing.java`：只允許明確的私有 IPv4、HTTP、合法埠號與 token，拒絕外部網域、公開 IP、使用者資訊及額外路徑。
- `CaptureProvider.java`：只提供 App 私有 cache/camera 內的指定拍照檔案，不暴露任意檔案。
- HTTP 上傳協定沿用 `PUT /api/uploads/{uuid}`；拒絕 HTTP 重新導向，避免傳送憑證到其他站點。
- 配對資料保存在 App 私有 SharedPreferences；Android 備份停用。APK 不包含任何使用者 token 或固定電腦位址。
- 使用者選取的照片先串流複製到 App cache，再以固定長度傳到電腦。重試沿用同一識別碼；成功後刪除該上傳暫存副本。
- 預覽只載入最近六張縮圖。

## 已知限制

前景傳送版本，未實作 WorkManager／Foreground Service；關閉 App 或系統回收程序後，不會恢復未完成佇列。請保持 App 在前景直到完成。系統相機拍攝的檔案暫存在 App cache，不會額外存到相簿。電腦 IP 改變後需重新配對。相機預覽與系統相機廠牌差異仍需真機驗證。

## 編譯

```powershell
python bootstrap.py
python build.py
```

建置工具保存在專案 `.tools/`，不修改系統 JAVA_HOME、不安裝 Android Studio／模擬器。bootstrap 從 Adoptium、Google Android SDK repository、Maven Central 下載並核對發布的 checksum；SDK 條款另存於 `.tools/ANDROID-SDK-LICENSE.txt`。

build.py 執行配對解析測試，使用官方 aapt2、javac、D8、zipalign、apksigner 產出簽章 APK，輸出到 `../web/android/`，供現有接收服務下載。Java 17 編譯，D8 JVM heap 上限 512 MB。

本機簽章金鑰位於 `signing/photoinbox.jks`，密碼保存在同資料夾的 `password.txt`。**請備份並勿公開此資料夾**；未來更新 APK 必須使用相同金鑰。正式發布時應改用專用 release 金鑰與受控憑證管理。金鑰與工具目錄已排除版本控制。

ZXing 3.5.3 使用 Apache-2.0，授權文字包含於 APK 的 assets 與此目錄。Android 原生 API 參考：[Camera2](https://developer.android.com/media/camera/camera2)、[APK signing](https://developer.android.com/tools/apksigner)。
