# 協定 v0.9.1（獨立版）

> 產品名稱只存在 `product.json` 的 `NAME`，文件內以「本產品」稱之，改名不需動本文。
> 本協定只依賴 Core 的**公開 API**（套件 `harness`，版本 `>=0.3.5,<0.4.0`，見 `product.json`），不引用任何外部 repo 的內部路徑。出處在附錄 A。

**總綱：協定就是控方向的準則。** 它只決定事情該往哪走、在哪交接、什麼情況要擋下。怎麼做，交給各個責任區和 skill。本框架不執行 worker、不做 sandbox、不常駐、不排程；派工一律由各 agent 自己的 harness 處理。

**一句話：** 以 **API 為唯一接縫**，只固定責任區邊界與交接。模組不互依，經 skill 與協定串成扁平星狀。hook 先機械處理（能自動修就修，不能就開 hub 工單），會斷 loop 的才擋下。完成靠契約續寫與 ticket，不靠收據。

## 0. 能力矩陣（必要 vs 可選）

每個要跑本產品的 harness，**只需要**這些：

| 必要 | 說明 |
|---|---|
| Python 3.10+ 標準庫 | 一支腳本：`python hook …` |
| 讀寫工作區內的本機檔案 | 工作區 = 含 `host-index.json`、`packs/`、`tickets/`、`hub/` 的目錄 |
| 讀結束碼與 JSON stdout | 每個指令在 stdout 印**一個** ASCII 安全的 JSON 物件（`ensure_ascii`）；錯誤為 `{"ok": false, "rc", "error", "fix"}`，stderr 為同內容的人讀文字（含 `Fix:`，指令用你實際呼叫的路徑） |
| Core（`harness`） | **只有**安裝的包含 Core domain（`domain/` 內有 `manifest.json`、`nodes.json` 或 `capabilities.json`）時才需要；純做法包不需要 |

以下都是**可選外掛**，不進核心：Drive 連接器的檔案級複製、agent 的排程／routines、網路、`jsonschema`（僅測試用）、以子行程呼叫 Core（預設改為行程內 import）。

工作區就是本機目錄。若要把檔案跟雲端對齊，用檔案級複製即可（不掛載、不同步資料夾）。**複製契約（append-only）：**

- 下載（雲端 → 本機）：`packs/<id>/<新版本>/`（只加新版，不改舊版）、`host-index.json`、可選的 `policy.json`。
- 上傳（本機 → 雲端）：`tickets/*.json`、`hub/*.json`（含 `_autofix.json`）只追加；若安裝或自動修改過登錄，一併上傳 `host-index.json`。

### 0.1 工作模式對照（來源系統 vs 本產品）

本產品抽自一套較大的 Core＋host 系統。工作模式都保留，但較輕：機器只擋不能歪的，其餘交給包的 skill。

| 模式 | 來源系統（Core＋host） | 本產品 | 機器擋 | 交給 skill／驗收者 |
|---|---|---|---|---|
| 分段路線 | 節點圖（`nodes.json`：owner、required inputs、outputs、`next_actions`、`return_to`）；host select／work／resume／submit；分階段交接封包 | 包的 `stages` 清單；`append --stage`；往回＝重做 | 階段順序、不跳非 optional | 每段怎麼做 |
| 每段關卡 | 純函式 gate（PASS／FAIL／UNKNOWN，fail-closed，沒有 gate＝UNKNOWN），綁在輸出 claim 上 | 離開階段時證據存在且符合形狀；關單同樣檢查 | 存在＋形狀 | 內容對不對 |
| 證據 | 型別化 refs，雜湊綁定固定的 artifact world；型別化限制（scope／unknown／waiver＋核准者）；submit 時重驗 basis | 工作區路徑，記在關單列；工單 log 雜湊鏈 | 路徑在工作區內、形狀 | 不對證據檔做內容雜湊 |
| 角色 | 節點 owner、輸出 owner；寫入帶 `writer_id`；交接區分作者與獨立驗收者（名稱不認證） | 單一寫入者 `ticket.agent`；包角色 `doer`／`reviewer` | 驗收者≠寫過 doer 階段的人；只有持有者能寫 | 角色說明（`show` 提示） |
| 交接 | 階段間傳封包＋預期雜湊 | log 交接列＋`show`；`claim` 接管（留紀錄） | 持有者寫入；接管可見 | note 的內容 |
| 權限層級 | recommendation＜selection＜path-local gate＜canonical gate（單調） | policy 層級 info／route／block／autofix；提示不擋 | block 擋關單 | — |
| 升級給人 | owner 決策（ASK） | 同一 drift key 回來兩次 → `zone: owner` | 只有 owner 能 claim | — |
| 收據／admission 歷史 | 可選收據歷史、commit marker、supersedes | 無；只追加的工單 log 就是紀錄 | — | — |
| 身分 | host 提供的 writer，不認證 | `--by`／`LOOM_AGENT`／預設，不認證 | 預設身分有標記；驗收者階段要明確名稱 | 真實身分屬 harness |

## 1. 主柱：API

| API（Core 公開） | 傳入 | 傳回 | 失敗 |
|---|---|---|---|
| `catalog` | domain 目錄 | `{"capabilities":[…]}` | 回傳碼 1 |
| `validate` | domain 目錄 | 人讀文字（含由紀錄投影的圖） | 不乾淨 → 回傳碼 1（**看不到**過期 `method_ref`） |
| `maintain` | domain | JSON `{findings,status,mutations:[],authority_effect:NONE}` | 有 finding 時回傳碼仍為 0，**要讀 JSON**；載入失敗 → 回傳碼 1、stdout 空 |
| `select`／`inspect`／`work`／`resume`／`submit`／`recover` | Core 既有參數 | Core 既有 JSON | Core 既有拒絕碼；`recover` 只回預錄指引 |
| **hook**（本產品加法） | 工作區；可選 `--close`、`--no-fix`、`--no-append`、`--core PATH` | JSON `{product, drift, fixed, hub}` | 回傳碼 **0** 放行（乾淨／info／已自動修）／**2** 擋下／**3** 工具錯誤／**4** 已交給 hub |

規則：API 名稱與簽章**只准加法、不准改**。Core 不改、不分叉、不內嵌；它是外部相依（已安裝，或以 `CORE_PATH`／`--core` 指到含 `harness` 的目錄）。hook 預設在同一行程內呼叫 Core；呼叫失敗才退回子行程。Core 只診斷，不推播、不修復、不常駐。記憶屬於各 agent 自己的 harness。

四個輔柱掛在 API 下，**協定只鎖跨區邊界欄位**：

| 柱 | 協定固定（邊界） | 區內自由 |
|---|---|---|
| 參數 | 跨區身分與連結（§4、§5） | 區內設定、模型、逾時、包內額外欄位 |
| 註冊 | `host-index.json` 的 `domain`／`capability_id`；未註冊不進契約、不開工單 | 安裝器怎麼擺檔 |
| 模組 | 技能包是插件，彼此不直接依賴（§1.2） | 包內做法、`SKILL.md`／`profile.md`、domain 內部欄位 |
| 可維護性 | 版本並存、工單只追加、圖檢查維持拓樸（§6） | 各包自己的續寫節奏 |

### 1.1 責任區

| 區 | 負責 | 不負責 |
|---|---|---|
| 協定／API | 方向：往哪走、在哪交接、什麼要擋 | 區內參數、排程、派工 |
| Core | 經 API 檢查 domain 與路徑 | 推播、修復、常駐、派工 |
| 技能包 | 契約與做法；關卡點跑 hook 並遵守回傳碼 | 不依賴別的包 |
| Agent 的 harness | 派工、認領 hub 工單、續寫 | — |
| hook | 分級、自動修、開 hub 工單、圖檢查 | 執行 worker、sandbox、常駐 |

### 1.2 星狀、扁平

模組**不得直接互依**；協作一律經 skill 與協定。出現包對包直接邊、扇入／扇出 ≥ 3、或循環，評 **route**，開 hub 工單。

## 2. 契約與續寫

- 身分：`pack.json` 的 `packId`、`version`（邊界欄位）。建議含 `minimumCoreVersion`、`files`（缺漏只記 info）。其餘欄位由包自訂。
- 做法：`SKILL.md` 或同等說明（例如 `profile.md`），可選 `references/`、`scripts/`、`domain/`。
- 續寫：不改已安裝版本；新內容發新版本目錄並存；工單只追加。
- 跨區連結只有：工單 → 契約（`packId`＋`version`＋`capability_id`，可選 `acceptance`）、工單 → 產物、hub 工單 → drift key。

**`done` 的含義：** 預設只表示「關單時 check 沒有 block 層 drift」，不表示工作已驗過。只有契約帶 `acceptance: {required: true, evidence?: [路徑…]}` 的工人單（`open … --acceptance [--evidence PATH …]`）才要驗收，規則只有一套：**證據在 open 時宣告**，關單時每個宣告的路徑都必須存在於工作區，不需再傳 `--evidence`；若 open 時沒宣告，關單必須傳至少一個 `--evidence PATH`（或已有存在的 `artifacts[].path`）；關單時多傳的每個 `--evidence` 路徑也都必須存在。證據路徑必須在工作區內。通過時寫入該列 log 的 `evidence`。未標的單行為不變，不另加審查。

## 3. 註冊與技能包

技能包就是 package，註冊就是安裝（`python hook install W PACK` 一行完成）：`pack.json` 是清單，`host-index.json` 是安裝紀錄。install＝登錄、remove＝取消登錄、新版並存。**不做包對包依賴宣告。** 未登錄的包不能當契約、不開工單。目錄形狀：`packs/<packId>/<version>/{pack.json, 說明檔[, domain/]}`。

兩種包（版面見 `PACKS.md`）：**Core 包**（有 `domain/`）登錄 `domain` = `packs/<id>/<ver>/domain`，每個 capability 一筆；**純做法包**（無 `domain/`，例如只有 `profile.md`）登錄 `{"domain":"packs/<id>/<ver>","capability_id":"<packId>","kind":"method"}`，只做檔案層檢查（不呼叫 Core）。`check` **只在**有任何已安裝的包含 Core domain（`domain/` 內有 `manifest.json`、`nodes.json` 或 `capabilities.json`）時才要求 Core（缺少 → `core_missing`）；工作區只有純做法包時，沒有 Core 也能 check、關單、驗收。金鑰＝`capability_id`；同一 `capability_id` 的另一版本用 `<id>@<version>`。重複＝相同 `capability_id` 且解析後路徑相同（autofix 刪除，保留第一筆）。

**一致性：** 包根目錄 `capability.json` 與 Core catalog 比對，只比對能對上的欄位：出現的 `cap.*` 引用必須存在於 catalog；純做法包的 `id` 必須等於登錄的 `capability_id`。不一致 → route（`capability_mismatch`）。其他欄位（`entryRoutes`、`operations` 等）詞彙不同，不比對。清單 `pack.json.files` 列出但不存在 → route（`pack_file_missing`）。

## 4. 設定接口（只鎖跨區欄位）

一個檔 `host-index.json`，固定：`owner`、`writer_id`、`capabilities.*.domain`、`capabilities.*.capability_id`。`owner` 是人；`writer_id` 是此工作區的**預設 agent 名**（`init --agent` 設定；`--by` 省略時用它，`open` 的 `agent` 預設也用它）。`ticket.agent` 才是「某張單目前由誰持有」，兩者不是重複參數。路徑以 `/` 書寫，hook 也接受 `\` 並正規化。其餘欄位區內自定。定位 Core 只用 `CORE_PATH` 或 `--core`。對照表預設在產品根目錄的 `policy.json`，工作區可用自己的 `policy.json` 覆寫（區內自由）。

## 5. 工單（ticket）

工人單：`tickets/<id>.json`。hub 單：`hub/<id>.json`。同一份 schema；工人單必有 `contract`，hub 單必有 `drift`。

必填：`id`、`status`（`open|in_progress|done|cancelled`）、`zone`、`owner`、`agent`、`log`。`log` **只追加**，每列含 `prev`＋`hash`；頂層另存 `head: {hash, n}`（最後一列的雜湊與列數，每次追加時更新）。
**`zone` 的值：** `worker`（`open` 開的工人單）、`hub`（hook 轉出、等 harness 派工）、`owner`（同一個 drift key 關兩次又出現，交給人）。

**單一寫入者：** 只有 `ticket.agent` 可寫（`owner` 與 `hook:*` 可開單或交接）。換手有兩條路，都留 log：① **交接**：持有者追加一列 `handoff_to`，再改頂層 `agent`；② **接管**（`claim`）：持有者不在時，任何人可明確接管，hook 追加一列 `takeover from <原持有者>`（`by` 為 `hook:takeover`，帶 `handoff_to` 與 `takeover`），再改頂層 `agent`；`zone=owner` 的單只有 `owner` 能 claim。寫錯人的 `Fix:` 先建議請原持有者交接，其次才是接管。
**單一正本：** 跨 agent 的工作，工單是指示與狀態的唯一正本。下一位要做什麼寫在交接列的 note；聊天只指向工單（W、T、「跑 show」），不重抄內容，兩份正本一定會對不上。接手的人先跑 `show W T`。
**身分：** `--by`，否則環境變數 `LOOM_AGENT`（每個 agent 的 session 設一次），否則預設：`append`／`close` 用工單目前的 agent，`open`／`claim` 用 `writer_id`。用預設身分寫入的列標 `by_default: true`；驗收者階段拒絕預設身分。`host-index.json` 可選 `agents`（已知名稱；對既有工作區 `init --agent NAME` 會加入）；第一次 `--handoff-to` 新名稱時自動登錄（交接列記 `agent_registered`），只有名稱與已知 agent 編輯距離很近（疑似打錯）時才警告、不擋。身分是名字，不是認證。
**階段（可選，由包宣告）：** `pack.json` 的 `stages` 是有序清單（`stage_id`、`role`、`optional`、`evidence`）。`append --stage NEXT` 前進。機器只擋：① 不得跳過非 optional 的階段；② 離開的階段，其宣告的證據必須存在且符合 `shape`；③ 關單時須在最後一階段（或之後只剩 optional），且走過的階段證據都在。往回（重做）一律允許。每一階段怎麼做是包的 skill，`show` 會印出方法檔中標題含該 `stage_id` 的段落。目前階段由 log 推得（不另存頂層欄位）；log 裡出現跳階或驗收者＝做事者，`check` 報 `stage_violation`（block）。
**證據形狀（可選）：** 每個證據可宣告 `min_lines`、`headings`、`patterns`、`folder`（`true` 或 `{"min_files": N}`：必須是資料夾且至少 N 個檔案，預設 1，遞迴計算，點開頭檔不算）、`verdict`（`words`、`min`、`items`，以及 `keys`／`keys_from`：每個宣告的 key 都要有一行 `key: AGREE|DISAGREE`，未宣告的 key 被拒；`keys_from` 是證據 kind 或 JSON 檔，取其頂層 key）。純機械檢查，管形式不管真假；內容對不對由驗收者判斷。宣告了形狀時，一個字的 review 過不了。
**證據 kind（通用包）：** 包以 kind（如 `data`、`script`、`metrics`、`brief`、`review`）宣告證據，附預設路徑與形狀；工單把 kind 綁到本次任務的路徑（`open --bind kind=path`，之後 `append --bind kind=path`，綁定寫在雜湊過的 log 列）。換任務不必改包。範例：`examples/research_brief/`。
**驗收規格 review spec（可選）：** 交接進驗收階段時用 `--spec FILE|JSON` 附上 `out_dir`（驗收者自己的輸出夾）、`sample`（抽查樣本或選法）、`defs`（定義與容差：單位、捨入順序、母體）、`extra_files`（驗收者還要寫的檔案與路徑，關單時必須存在）。寫在交接列、`show` 醒目列出；缺漏或空值只提示，不擋。
**軟角色：** 包可宣告 `roles`（例如 `doer`、`reviewer`）並為階段指定角色。唯一機械規則：在 `doer` 階段寫過列的人，不得寫或關閉 `reviewer` 階段（接管後也不行）；做事者只能用交接進入驗收（`append --stage review --handoff-to <驗收者>`）。其餘角色說明只是提示。
**防竄改範圍：** `check` 驗 ① 雜湊鏈、② `head` 與實際 log 的雜湊／列數（抓出被刪的最後一列）、③ 頂層 `status` 等於最後一列的 `status`、④ 頂層 `agent` 等於 log 推得的持有者。它能抓**意外修改與漂移**；若有人把 log、`head`、`status`、`agent` 一致地改掉，抓不到（不是防惡意）。沒有 `head` 的舊單（0.8.2 以前）略過 ②，下一次追加後補上。
**關閉工人單：** `close`／`append --status done` 會跑與 `check` 相同的偵測（不做 autofix、不開單），並**一次列出所有拒絕原因**（block 層 drift、缺少的驗收證據、hub 單的 drift key 仍在），每條附 `Fix:`，回傳碼 2。route 層不擋工人單關單。要放棄工作，用 `append --status cancelled`（即使 check 會擋、也不需證據）；`close` 沒有 `--status`。沒有覆寫旗標。
**關閉 hub 單：** 驗收條件為「再跑 hook，這個 drift key 不在」。未通過不得關單。下一次 `check`（非 `--no-append`）若該 key 已不在，hook 會自動把還開著的對應 hub 單改為 `done`（寫一列 `hook:route`）。
**第二階段（暫緩）：** 若出現繞過或多人同時寫，再把工單改成 Core 的 append-only 角色（經 `Harness.write`）。

## 6. hook：三層（自動修／交給 hub／擋下）

對照表（`policy.json`，一處為準，區內可覆寫）為每個 drift 類型指定一層。機械優先，只有需要判斷時才開單給 agent：

| 層 | 誰做 | 何時 |
|---|---|---|
| **autofix** | hook 自己修，寫一筆可逆紀錄到 `hub/_autofix.json`，不開工單 | 有標準解且安全可逆：去掉 UTF-8 BOM、刪除重複登錄（保留第一筆）、懸空登錄若只有唯一對應路徑則改寫。可用 `--no-fix` 關閉。 |
| **route** | hook 開一張 hub 工單（每個 drift key 一張，重跑會去重），**只寫負責的責任區或 skill**；由該 agent 的 harness 派工。工單含 drift 類型、證據（路徑、圖片段）、`responsible`、驗收句 `rerun hook, this drift key absent`。 | 沒有標準解：未登錄的包、無法唯一對應的懸空登錄、登錄的 id 不在 catalog、模組直接邊／循環／高交會、拓樸改變、其他 maintain finding、Core 版本超出範圍、**圖缺口**（`graph_gap`）、`capability_mismatch`、`pack_file_missing`。 |
| **block** | 回傳碼 2，不關工人單 | 會讓 loop 斷掉或破壞邊界／完整性。 |
| **info** | 只記錄，回傳碼 0 | 區內建議欄位、`minimumCoreVersion` 高於現行 Core。 |

**圖缺口（`graph_gap`）：** Core 的 validate 通過，但 (a) 沒有入口節點且沒有任何 capability 在 `inputs` 宣告外部輸入，或 (b) 有 `unsatisfied_inputs` 既無節點產出、也沒有任何 capability 在 `inputs` 列出 → route（不是 block）。Core 本身不把這當錯誤；「capability 宣告的 `inputs` 視為由外部提供」是本產品的收斂規則（避免對「輸入由工作區外提供」的包誤報）。刻意的缺口可在工作區 `policy.json` 的 `waive` 加入 drift key（`type|target`）；被豁免者出現在輸出的 `waived`，不開單。

**Core 找不到：** 單一 block（`core_missing`），訊息指向 `CORE_PATH`／`--core`，不連帶產生 domain 錯誤。

**輸出：** stdout 為 JSON，stderr 為人讀摘要（每個 drift 附 `fix:`；錯誤附 `Fix:` 與要下的指令）。回傳碼不變。

升級：同一個 drift key 被關單兩次後又出現，工單的 `zone` 改為 `owner`（交給人），不再視為 hub 派工。

hook 點：抽完 domain／改完技能包之後；登錄／安裝時；關閉工單之前。圖的邊來自 Core 紀錄與登錄／契約連結。修復由 skill 或人做（自動修除外）。JSON 不可帶 UTF-8 BOM（hook 會自動去掉，除非 `--no-fix`）；子行程呼叫 Core 時設 `PYTHONIOENCODING=utf-8`。路徑大小寫依作業系統原樣比較，不相等就不合併。

## 7. 已決

已決：status 值；單一寫入者；第二階段暫緩；不再使用 warn，改走 autofix／route／block；框架不派工、不做 sandbox。擋下只用於完整性或會斷 loop 的情況。

---

## 附錄 A　provenance（出處，非相依）

本協定抽自作者的一套私有工作系統（Core `harness` 0.3.8）的設計與實測；僅供追溯，執行期不依賴該系統的 repo。Core 行為依據其公開 API：`validate`／`maintain`／`catalog` 的輸出與回傳碼、由 `nodes.json` 投影的圖、`maintain` 的 `stale_reference`／`stale_node_binding`、`HostSession.catalog` 會靜默略過未知 `capability_id`、`Harness.load`／`write`。
