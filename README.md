# Phosphor（啟明）

把 Surface Pro 7 變成 Windows 電腦專用的延伸觸控螢幕。Debian 13 + linux-surface 核心 + Sway + Moonlight，從隨身碟就能用，也可以安裝到內建硬碟並自動更新。主電腦要執行 [Apollo](https://github.com/ClassicOldSong/Apollo)。

個人專案，只在一台 Surface Pro 7 上用過，不提供任何保證。安裝到內建硬碟會清空 Windows。

系統在網路上的名稱是 `surface-display`。

## 建置

需要 Debian 或 Ubuntu（WSL2 也可以）、root 權限、約 15 GB 空間。腳本只產生映像檔，不碰實體磁碟。

```bash
sudo apt install mmdebstrap debian-archive-keyring curl gpg fdisk e2fsprogs dosfstools mtools uuid-runtime git zstd
sudo ./build.sh
```

加上 `--ssh-key ~/.ssh/id_ed25519.pub` 可以用 SSH 除錯（只接受金鑰，只限區域網路）。不加就不安裝 SSH。

結果在 `out/surface-display.img`。推送到 GitHub 也會自動建置，在虛擬機測過開機、安裝、更新和失敗退回後，才放到 Releases。

## 寫入隨身碟

用 [Rufus](https://rufus.ie) 選映像檔，並選「DD 映像」模式。**隨身碟的資料會全部清空**，先確認選對磁碟。

## 第一次開機

1. 先備份 Surface 的 BitLocker 金鑰。
2. Surface 關機。按住**音量減**，再按一下電源鍵，看到標誌後放開，就會從 USB 開機。
3. Secure Boot 要設成允許第三方：關機後按住**音量加**再按電源鍵進入韌體設定，把 Secure Boot 改為「Microsoft & 3rd party CA」。
4. 如果 Secure Boot 已關閉，略過第 3 步和這一步。否則 surface 核心需要先匯入金鑰，否則會自動改用 Debian 核心，**這時觸控可能不能用**。匯入一次就好，需要接鍵盤：
   - 開機選單平常不顯示。看到 Surface 標誌後連按 Esc，再選「Enroll linux-surface Secure Boot key」。
   - 選 Enroll key from disk，再選 SURFBOOT 裡的 `surface.cer`，確認後重新開機。
5. 進入主畫面後：設定 Wi-Fi，再設定主電腦並配對，然後按「菜單」→「系統檢查與更新」。

## 操作

- **版面**：每一頁左邊是內容（最多兩欄），右邊的面板放說明和動作，主要按鈕固定在右下角。直放時面板移到下方。
- **主畫面**：左邊是時鐘、Wi-Fi 和電量，右邊是連線區，右上角兩個圓形按鈕是菜單和電源。「菜單」有六格：Wi-Fi、主電腦（打開 Moonlight 也在這裡）、瀏覽器、檔案（硬碟空間與資料碟也在這裡）、鏡頭、系統檢查與更新（自我檢查、存下回報和終端機也在這裡）。主電腦正在用 Surface 的鏡頭時，上方會顯示「鏡頭使用中」。
- **短按電源鍵**是返回鍵：串流 → Moonlight → 主畫面；瀏覽器、終端機和其他頁面 → 主畫面。已經在主畫面時是**熄屏**，再按一下或碰螢幕就亮回來；有設定 PIN 時要重新輸入（可以在「菜單」關掉）。快速連按兩下會直接關閉 Moonlight。
- 串流的聲音只從主電腦出；Surface 只有開著瀏覽器時才出聲。
- **音量鍵**調整 Surface 的螢幕亮度；瀏覽器開著時改為調音量。
- **陪伴模式**：在主畫面選「陪伴」再按「連線」。不傳畫面，只傳資料，幾乎不占 Wi-Fi。時鐘、遊戲、媒體三個畫面跟著主電腦自動切換，也可以左右滑自己選；往上滑打開啟動台，短按電源鍵回主畫面。配對過以後，「自動連線」也會進入主畫面選的模式。設了熄屏後要 PIN 的話，要先解鎖才會進入。
  - 主電腦要執行「Phosphor 連接助手」（`helper/`）。到「菜單」→「主電腦」按「配對連接助手」，兩邊的六位數一樣就都按「相同」。之後打開陪伴模式就會自動連上。
  - 啟動台的程式是主電腦上的一個資料夾，在助手的選單按「編輯啟動台」，把捷徑放進去就會出現，最多八個。
  - FPS 要先在助手的選單按「允許讀取 FPS…」，再登出並重新登入 Windows。遊戲沒有自動認出來時，也在選單裡指定。
  - 歌詞預設關閉。打開後，歌名和歌手會送到 lrclib.net 查詢。
  - 待辦、倒數日、便箋和遊戲筆記存在 `~/.config/surface-display/companion.json`，更新系統會帶過去，不會送到主電腦。
- **瀏覽器**：沒有預裝。到「菜單」→「瀏覽器」按「安裝 Brave」，會從 Brave 官方的 GitHub 下載（約 220 MB，安裝後約 490 MB）。單指左右滑動可以換上一頁、下一頁，內建擋廣告。開著時每天檢查一次新版，下載好後在下次打開時換上。短按電源鍵關閉並回到主畫面，下次恢復分頁；關不掉時再按一次會強制結束。以前裝的 Firefox 和資料會留著，可以在同一頁打開或移除。
- **看影片的發熱**：瀏覽器會告訴網站不能播 AV1，因為 Surface Pro 7 的顯示晶片不能解 AV1，只能靠處理器硬算；網站會改給 VP9、HEVC 或 H.264。開著瀏覽器時，「降溫模式」把處理器最高速度限制在 60%，關閉後還原；可以在「瀏覽器」頁關掉。用超過一分鐘後，那一頁會顯示上次的最高溫度，以及影片是不是由顯示晶片解碼。
- **懸浮鍵盤**：在瀏覽器裡碰到輸入欄位就會出現，按住上方可以拖動。支援拼音（繁體、簡體）、英文、符號、方向鍵和複製貼上；網址、密碼這類欄位先用英文。按「收起」後會留下小按鈕，要用時再按。
- **檔案**：「菜單」→「檔案」可以瀏覽下載、資料碟和隨身碟（FAT32、exFAT、NTFS），能打開、複製、移動、改名、新增資料夾和刪除。刪除不能復原。拔掉隨身碟前先按「安全退出隨身碟」。圖片、PDF、影片等由瀏覽器打開，要先安裝。
- **終端機**：「菜單」→「系統檢查與更新」→「終端機」。懸浮鍵盤多了 Esc、Tab、Ctrl 和方向鍵。短按電源鍵只是收起畫面，正在執行的工作會繼續；輸入 `exit` 才會結束。使用一般權限，沒有管理員密碼，所以不能安裝套件。更新系統時，只保留「檔案」頁看得到的檔案。
- **自動連線**：主電腦上線就自動亮屏並連線，用上次選的畫質。「菜單」裡的「自動連線」可以關掉。按電源鍵離開後不會自動連回去，直到主電腦重新上線、熄屏後再碰一下，或自己按「連線」。連續失敗 3 次後，改成每 5 分鐘試一次；熄屏時會等有畫面才亮。
- **畫質**：省頻寬、全解析度、文字、最清晰。「文字」的清晰度和「最清晰」一樣（4:4:4），但每秒 30 幀、最多 40 Mbps，適合看文件和寫程式。串流超過 1 分鐘而且有 3% 以上的畫面沒顯示出來時，主畫面會建議換哪一檔。
- **螢幕方向**：「菜單」裡選「橫放」「直放」或「直放反向」，整個畫面、觸控、筆、瀏覽器和串流都會轉。開機動畫維持橫放。
  - **自動**：找到方向感應器時才會出現這個選項，跟著機身轉。串流的解析度在連線時就決定了，所以串流中不會自動轉；轉向後要重新連線，長寬才會對調。
  - Surface Pro 7 的方向感應器在新核心上常常沒有啟動（linux-surface 的 issue 2140）。`surface-sensor` 開機後會重新綁定一次驅動；還是沒有出現的話，就只能手動選。
  - 直放時傳到主電腦的鏡頭畫面不會跟著轉，Surface 上的預覽才會。
- **自我檢查**：更新後在「系統檢查與更新」按一下，會用前後鏡頭各拍一段（不儲存），再請你點五個圓圈量觸控偏差。
- **存下回報**：把系統檢查、串流成績、自我檢查和錯誤紀錄存成文字檔，放進資料碟；沒有資料碟就放在下載。裡面可能有網路和裝置名稱，不要公開張貼。
- **動畫**：換頁、亮屏、彈窗、按鈕和提示有短動畫（0.5 秒以內，播完就停）。「菜單」裡的「介面動畫」可以全部關掉。鍵盤的按鍵沒有動畫，串流畫面也不受影響。
- **鏡頭**（實驗）：預覽前後鏡頭的畫質。驅動平常不載入，打開這一頁才啟用；預覽不儲存也不傳送。前鏡頭的預覽左右相反，像照鏡子。Intel 的韌體不能散布，所以映像裡沒有；第一次打開鏡頭時會從 Microsoft 的驅動包下載（31 MB）。剛啟動時自動曝光會來回調整，所以等亮度穩定才換上新畫面（最多 2.5 秒）；換色彩不必重新啟動鏡頭。
- **鏡頭傳到主電腦**（實驗）：Surface 會變成標準的網路攝影機（ONVIF Profile S），Windows 11 不用裝軟體。
  1. 在 Surface 的鏡頭頁開啟「傳到主電腦」，再離開鏡頭頁。
  2. 主電腦到「设置 → 蓝牙和其他设备 → 摄像头」搜尋網路攝影機，加入 `surface-display`。只要做一次。
  3. **加入後等約 30 秒再使用**。太快打開，Windows 第一次會等 20 秒後失敗，再開一次就好。
  4. 找不到時，把主電腦的這個網路改成「专用」再搜尋。

  主電腦打開攝影機才會拍攝，而且只接受設定好的那台；內容沒有加密，只在自己的區域網路使用。畫面是 1080p 或 720p、每秒 30 張。OBS 等軟體也能直接讀 `rtsp://surface-display.local:8554/camera`。
- **選擇主電腦**：還沒設定時，主畫面會自動搜尋同一個網路裡執行 Apollo 的電腦，點一下就開始配對。之後要換主電腦，按「菜單」→「主電腦」。搜尋不到時可以手動輸入位址。
- **效能數字**：串流時左上角的幀率、延遲等數字預設不顯示。需要時到 Moonlight 的設定開啟「Show performance stats while streaming」，主畫面的「連線」也會套用。
- **安裝到內建硬碟**：「菜單」→「系統檢查與更新」→「安裝到這台 Surface…」。會**清空整個內建硬碟**，包括 Windows，無法復原。
  - 先備份檔案，並用另一支隨身碟做好 [Windows 復原磁碟](https://support.microsoft.com/surface-recovery-image)。
  - 系統、Wi-Fi、配對和設定會照隨身碟目前的樣子搬過去，隨身碟不會改動。中途失敗可以用隨身碟開機重來。
  - 只在從 USB 開機、接著電源、而且剛好有一個 NVMe 硬碟時才會執行。硬碟要和畫面上確認的是同一個。
  - 系統固定占 8 GB（開機分割區和兩個系統區），其餘空間是下面的資料碟。重新安裝也會清空資料碟。
- **資料碟**（只限安裝在內建硬碟的系統）：內建硬碟的其餘空間可以當主電腦的網路磁碟機，連線方法和密碼在「菜單」→「檔案」→「硬碟空間與資料碟」。同一頁上方有整個硬碟的空間分佈圖。舊版安裝的系統不用重裝，在同一頁按一下就能用空白空間建立。
  - 用核心的 ksmbd 提供 SMB3，要求簽章和密碼，防火牆只放行設定好的主電腦。內容沒有加密，只在自己的區域網路使用。
  - 斷線保護：複製到一半斷線時，那個檔案要重新複製，已經存好的檔案不受影響，連線恢復後可以馬上再用；寫入時每 3 秒把資料寫進硬碟；主電腦還開著檔案時，關機、重新開機和更新會先提醒。
  - 更新系統不會動到資料碟。這不是備份，重要的檔案請另外留一份。
- **開機 PIN 與加密**（只限安裝在內建硬碟的系統，預設沒有開啟）：「菜單」→「設定 PIN 與加密」。
  - 加密範圍：資料碟，以及整個使用者資料夾（配對、瀏覽器、下載）、Wi-Fi 和系統紀錄。系統區沒有秘密，不加密。
  - 每次開機要輸入 PIN（6 到 12 個數字）。熄屏後也要輸入，可以關掉；鎖著時仍會自動連線，離開串流就回到輸入 PIN 的畫面。
  - 設定時會顯示一組 24 個字的復原金鑰，要自己保存。忘記 PIN、安全晶片被重設時只能靠它；兩個都遺失，資料救不回來。
  - **設定時會刪除資料碟裡的檔案**，要先搬走。舊資料、另一個系統區和空白處都會清掉。開啟後不能關閉，要重新安裝。
- **自動更新**（只限安裝在內建硬碟的系統）：開機 10 分鐘後和每 6 小時檢查一次 Releases，在背景下載並準備好，再於主畫面提示。**按下「重新開機並更新」才會套用**，沒按的話，平常重新開機仍是原本的版本。串流時不會開始下載。更新完成或退回舊版時，主畫面也會說明。每次下載整個系統，約 600 MB。
  - 內建硬碟有兩個系統區，更新寫進沒在用的那一區。新版的主畫面沒有正常執行，就自動回到原本的版本，並略過那一版。
  - Wi-Fi、配對和設定會帶到新版；自己改過的其他系統檔案不會。
  - 「系統檢查」頁可以手動檢查，或關掉「自動更新」。
  - 下載走 HTTPS，核對 SHA-256，而且更新資訊要有正確的簽章（見「發布」）。只有版本 126 以後的系統會檢查簽章。自己 fork 的話，請改 `overlay/etc/phosphor-update` 的網址，並換成自己的公鑰。
- **加密**：`surface-vault`（root，由 `/run/surface-vault.sock` 啟動，只有 display 能連）。LUKS2，鑰匙用 `systemd-cryptenroll` 交給 TPM，要有 PIN 才能取得，猜錯次數由 TPM 限制；沒有綁定 PCR，因為更新會改變開機狀態。解鎖後掛載在 `/run/vault`，再把個人資料放回原本的位置。`/etc/phosphor-vault` 存在就代表已加密，換版本時只帶這個標記，不會把個人資料複製到系統區。
- **開機動畫**：Plymouth 主題，由 `tools/make-splash.py` 產生，改設計後重新執行再提交。`phosphor-handover` 會等動畫播完才交接，最後一張留到 Sway 接手；15 秒沒接手就改顯示文字。要看完整開機訊息，在開機選單按 `e`，刪掉 `quiet splash` 並加上 `nosplash`。
- **更新隨身碟時保留設定**：`tools/backup-settings.py` 從舊隨身碟取出 Wi-Fi、配對和畫質，`tools/add-settings.py` 放進新映像，第一次開機自動還原。這兩步都在自己的電腦上做，含設定的檔案不要上傳。
- **瀏覽器**：`surface-browser` 負責安裝、更新、移除、打開和關閉，程式在 `~/.local/share/phosphor/brave`，個人資料在 `~/.config/phosphor-brave`；共用設定在 `/etc/brave/policies/managed/phosphor.json`（關閉獎勵、錢包、VPN、AI 和使用統計）。下載走 HTTPS，並核對官方公布的 SHA-256。`share/surface/no-av1` 是用 `--load-extension` 載入的小擴充功能，只負責回答「不能播 AV1」。Firefox 改用 `media.av1.enabled=false`。
- **陪伴模式**：`phosphor/companion.py` 是外框、手勢和配對，`faces.py` 是各個畫面，`draw.py` 畫山脈和唱片，`mate.py` 是資料，`peer.py` 是連線。主電腦連到 Surface 的 TCP 8560，一行一則 JSON；離開陪伴模式就不再聽。用 CPU 繪圖，所以唱片只有中間的封面在轉。
- **連接助手**：`helper/`，C# 的系統匣程式，要有 .NET 10。用 `dotnet publish helper/PhosphorLink.csproj -c Release -o 輸出資料夾` 產生一個 `PhosphorLink.exe`。不需要系統管理員權限，也不裝驅動，所以沒有處理器溫度，改顯示時脈。沒有連線時不讀任何資料。
- **降溫模式**：`surface-browser` 開著時調低 `intel_pstate/max_perf_pct` 和各核心的 `energy_performance_preference`，權限由 `/etc/tmpfiles.d/phosphor-cpu.conf` 開放給 video 群組。影片是否用硬體解碼，是看 `/proc/<pid>/fdinfo` 的 `drm-engine-video` 有沒有增加。
- **懸浮鍵盤**：`surface-keyboard`，在瀏覽器、終端機和替檔案命名時使用。用 `input-method-v2` 送中文、`virtual-keyboard-v1` 送按鍵，拼音由 librime 處理；選字習慣存在 `~/.config/surface-display/rime`，不會傳出去。
- **檔案**：畫面在 `phosphor/storage.py`，動作在 `share/surface/files.py`。跨裝置移動會先完整複製再刪除原檔；沒複製完的檔案以 `.複製中-` 開頭，失敗或取消時清掉。隨身碟由 `surface-usb`（root）掛載到 `/run/media/surface`，不碰內建硬碟和開機用的隨身碟。
- **終端機**：`surface-terminal` 用 foot 開啟 tmux 工作階段 `main`，設定在 `/etc/xdg/foot/phosphor.ini` 和 `/etc/phosphor-tmux.conf`。
- **亮度**：音量鍵調整，每次都存進 `~/.config/surface-display/brightness`，開機時由 `surface-brightness restore` 套用，更新系統也會帶過去。
- **低電量提示**：沒接電源時，降到 20%、10%、5% 各提醒一次，用 gtk4-layer-shell 疊在全螢幕串流上；10% 以下會留著，直到按「知道了」或接上電源。降到 3% 會在 30 秒後自動正常關機，接上電源就取消。
- **熄屏**：沒有串流也沒有操作 10 分鐘就關背光，碰一下或按任何鍵恢復。Moonlight 開著而主電腦在線時不熄屏。
- 畫質定義在 `overlay/usr/local/bin/surface-session`。

## 發布

GitHub 建置並通過測試後只會存成草稿，在自己的電腦簽章後才公開，所以 GitHub 帳號被盜也裝不進假的更新。

1. 第一次先執行 `python tools/sign-release.py init` 建立金鑰並設定密碼，再提交產生的公鑰 `overlay/etc/phosphor-update.pub`。沒有公鑰時建置會失敗。
2. 私鑰在專案外層的 `簽章金鑰/`，不會上傳。**請另外備份並記住密碼**；遺失的話，已安裝的系統不能再更新，只能用隨身碟重裝。
3. 每次建置完成後執行 `python tools/sign-release.py`。它會先確認更新檔是由 `build.yml`、從本機也有的紀錄建置出來的，再要求輸入密碼。

每月一號會自動建置一次，取得系統的安全修補；通過後開一個 issue 提醒簽章。

## 安全設計

- 陪伴模式由主電腦連到 Surface，主電腦不用開放連接埠。TLS 1.3；配對時兩邊比對六位數，之後主電腦只認那張憑證，Surface 只存密鑰的雜湊值，主電腦的密鑰用 Windows 帳號加密。Surface 只能要求固定的幾種動作（播放控制、音量、麥克風靜音、截圖、打開啟動台裡的捷徑），不能執行別的指令。
- 從隨身碟開機時，內建硬碟（NVMe）一出現就設為唯讀，也不會自動掛載。只有使用者在畫面上確認「安裝到這台 Surface」時才會暫停。
- 擴展分割區前，會確認開機磁碟是 USB，而且 UUID 相符。
- 沒有密碼可以登入，防火牆預設擋掉連入。**沒有設定 PIN 與加密時，任何拿到 Surface 的人都能讀取全部資料**，包括 Wi-Fi 密碼和主電腦的配對。
- 隨身碟不能加密，裡面同樣存有 Wi-Fi 密碼和配對資料，請保管好或清除。
- 加密防的是遺失和被偷。Secure Boot 關閉時，擋不住有人拿走、改掉系統再還回來。開機中而且沒有鎖定的 Surface 被拿走時，也仍然是打開的。

## 檔案

| 檔案 | 用途 |
|---|---|
| `build.sh` | 建置映像 |
| `provision.sh` | 在新系統裡面執行的設定步驟 |
| `config.env`、`packages.txt` | 版本、來源、套件清單 |
| `overlay/` | 直接放進系統的檔案 |
| `overlay/usr/local/bin/surface-ui` | 啟動觸控主畫面 |
| `overlay/usr/local/share/surface/phosphor/` | 主畫面的內容：`core.py` 是判斷和讀寫，`widgets.py` 是共用元件，其他依頁面分開 |
| `overlay/usr/local/bin/surface-check` | 系統檢查 |
| `overlay/usr/local/sbin/surface-install` | 安裝到內建硬碟 |
| `overlay/usr/local/sbin/surface-disk` | 建立資料碟並分享給主電腦 |
| `overlay/usr/local/sbin/surface-slot`、`surface-update` | 兩個系統區與自動更新 |
| `overlay/usr/local/sbin/surface-vault` | 開機 PIN 與加密 |
| `overlay/usr/local/bin/surface-rotate`、`sbin/surface-sensor` | 螢幕方向，以及讓方向感應器出現 |
| `helper/` | 主電腦的連接助手；`helper/tests/` 是它的測試，在 Windows 執行 |
| `tools/preview-ui.py` | 用實際的程式產生每一頁的預覽（橫放與直放） |
| `tools/sign-release.py` | 簽章並發布更新 |
| `tests/` | `python tests/test_static.py` 可在 Windows 執行 |

## 還沒做

自動選路、熱點、直連（使用者決定擱置）。

已知限制：shim 和 GRUB 不會跟著自動更新，要重新安裝才會換新。

## 使用的專案

Releases 裡的映像包含 Debian、linux-surface、[Moonlight](https://github.com/moonlight-stream/moonlight-qt)（GPL-3.0）和 [sp7-camera-dkms](https://github.com/RWS-HeNa93/sp7-camera-dkms)（GPL-2.0）。版本和來源固定在 `config.env`，修改寫在 `build.sh`。各元件依自己的授權條款。
