# schoolwar-bot

「全台學校領土戰」自動遊玩腳本（Python + Selenium，支援 Chrome／Chromium／Firefox）。

腳本會自動選擇可用的瀏覽器前往遊戲頁面，**等使用者手動完成 Cloudflare／Turnstile 真人驗證**後，自動選擇終端輸入的指定學校，並開始自動攻擊／補血；遇到「動物點名」圖形驗證時會隨機點選項直到通過。

> 僅供個人學習與測試使用。使用自動化程式可能違反遊戲規則，請自行評估風險並遵守網站規範。

## 功能

- 開啟瀏覽器後等待使用者手動通過 Cloudflare／Turnstile 驗證（`#humanBox`），**不會嘗試自動繞過**
- 自動搜尋並選擇「台中一中」（地圖資料名稱為「臺中一中」）
- 自動關閉「怎麼玩」、私訊、每週戰報、滅校通知等彈窗
- 自動判斷補血或攻擊：
  - 自己的據點血量比例低於門檻（預設 75%）→ 選血量最少的據點補血
  - 否則選血量最少的可攻擊據點（`.node.can`）攻擊
- 點擊「攻擊／補血」按鈕的間隔在 **0.15～0.20 秒**之間隨機
- 找到可攻擊／可補血目標後，預設會持續鎖定該目標，直到它不可操作或被列入黑名單；可用 `--target-lock N` 改成鎖定 N 秒
- 自動拖曳／放大地圖，把目標據點移進可點擊區域
- 出現「動物點名」圖形驗證（`#checkBox`）→ 隨機點選項，失敗就重試直到通過
- 所有點擊皆為 WebDriver 真實滑鼠事件

## 環境需求

| 項目 | 說明 |
|---|---|
| Python | 3.9 以上（實測 3.14） |
| Selenium | 4.6 以上（實測 4.53.0） |
| 瀏覽器 | Firefox、Chrome 或 Chromium；預設優先使用 Firefox |
| WebDriver | 通常不用手動安裝，Selenium Manager 首次執行時會自動下載並快取 |
| 桌面環境 | 需要手動完成真人驗證，因此需要圖形介面（不建議 `--headless`） |
| aiohttp | 只有跑 `mock_server.py` 本地測試時需要 |

## 安裝

```bash
git clone https://github.com/colinisgod1106/schoolwar-bot.git
cd schoolwar-bot

# 只跑自動遊玩腳本
pip install selenium

# 或一次安裝全部（含 mock_server.py 需要的 aiohttp）
pip install -r requirements.txt
```

## 使用方式

```bash
python3 schoolwar_bot.py
```

執行後預設會優先嘗試 Firefox，找不到時再回退到 Chrome／Chromium。若瀏覽器出現 Cloudflare／Turnstile 驗證畫面，請**手動完成驗證**；驗證通過後腳本會自動選校並開始遊玩。按 `Ctrl+C` 可中止並關閉瀏覽器。

### 參數

| 參數 | 預設 | 說明 |
|---|---|---|
| `--url` | `https://schoolwar.yunhaigames.com/` | 遊戲網站網址 |
| `--school` | `台中一中` | 要加入的學校（搜尋時會自動嘗試「臺」／「台」寫法） |
| `--min-delay` | `0.15` | 每次點擊後的最短間隔（秒） |
| `--max-delay` | `0.20` | 每次點擊後的最長間隔（秒） |
| `--heal-threshold` | `0.75` | 我方據點血量比例低於此值時優先補血（0～1） |
| `--captcha-retry-delay` | `0.5` | 圖形驗證每次隨機點選後，間隔多久再試下一次（秒） |
| `--target-lock` | `0` | 攻擊／補血目標鎖定秒數；`0` 表示持續到目標不可操作才重新選擇 |
| `--browser` | `auto` | `auto`、`firefox`、`chrome` 或 `chromium`；`auto` 會優先嘗試 Firefox |
| `--profile-dir` | 無（每次使用乾淨的暫存 profile） | 指定目前瀏覽器的設定檔資料夾，可保留 cookie／已選學校 |
| `--headless` | 關閉 | 不顯示瀏覽器視窗（僅供測試；無法手動完成 Turnstile） |
| `--window-size` | `1280x900` | 瀏覽器視窗大小 |

範例：

```bash
# 連到本地端伺服器
python3 schoolwar_bot.py --url http://localhost:8000/

# 保留登入狀態，下次不用重新驗證與選校
python3 schoolwar_bot.py --profile-dir ./bot-profile

# 明確使用 Firefox（也可指定 chrome 或 chromium）
python3 schoolwar_bot.py --browser firefox

# 提高補血門檻（血量低於 85% 就補）
python3 schoolwar_bot.py --heal-threshold 0.85

# 改成最多鎖定 30 秒；未指定時會持續鎖定到目標不可操作
python3 schoolwar_bot.py --target-lock 30
```

## 運作流程

1. 依 `--browser` 啟動 Firefox／Chrome／Chromium；`auto` 會優先嘗試 Firefox，失敗再回退 Chrome/Chromium。
2. 等待頁面載入完成（選校頁出現或地圖資料載入）。
3. 若出現 `#humanBox` 真人驗證：只等待使用者手動完成，完成後自動繼續。
4. 在選校頁輸入「臺中一中」→ 點選學校 → 按「插旗參戰」。
   - 過程中若真人驗證或彈窗突然擋住畫面，會暫停選校並回主迴圈等待，不會中斷程式。
5. 主迴圈：
   - 處理彈窗（`#howBox`、`#dmBox`、`#wbSplash`、`#wbBox`、`#wipe`）。
   - 處理圖形驗證（`#checkBox`），隨機點選項直到通過。
   - 依盤面決定補血或攻擊，必要時拖曳／放大地圖並點選目標據點。
   - 以真實點擊按下 `#actBtn`，間隔隨機落在 `--min-delay`～`--max-delay`。
   - 每 20 次點擊在 log 顯示攻擊／補血次數與最近 20 次點擊間隔。

## 本地測試（可選）

`mock_server.py` 是一個極簡假後端（aiohttp），提供靜態網頁與 `/ws` 假遊戲，可在不連線到正式網站的情況下測試腳本。

```bash
# 終端機 1：啟動假後端（預設 port 8001）
python3 mock_server.py --port 8001 --captcha-every 25

# 終端機 2：執行腳本（可加 --headless）
python3 schoolwar_bot.py --url http://127.0.0.1:8001/ --headless
```

`mock_server.py` 的行為：

- `/api/conf` 回傳空的 Turnstile key，跳過真人驗證
- 接受 `hello`、`hit`、`checkAns` 等 WebSocket 訊息
- 每 `--captcha-every` 次 `hit` 觸發一次圖形驗證，並有 55% 機率故意答錯以重送題目
- 週期性扣減玩家主營血量，用來驗證「自動切換補血」邏輯

## 專案結構

```
schoolwar-bot/
├── schoolwar_bot.py   # 自動遊玩腳本（主程式）
├── mock_server.py     # 本地測試用假後端（aiohttp）
├── requirements.txt   # Python 套件需求
├── .gitignore
└── README.md
```

## 注意事項

- **真人驗證不會被自動繞過**：`#humanBox` 的 Turnstile 與 Cloudflare 驗證都必須由使用者手動完成。
- 第一次執行時 Selenium Manager 需要網路下載對應的 WebDriver；若被網路環境阻擋，請依所選瀏覽器自行安裝 chromedriver 或 geckodriver 並放進 `PATH`。
- 若 `auto` 找不到瀏覽器，請改用 `--browser firefox`、`--browser chrome` 或 `--browser chromium`，讓錯誤訊息更容易定位。
- 網站的 DOM／class 若改版，腳本可能需要跟著調整。
