# 協定 v0.8.2（獨立版）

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
| 讀結束碼與 JSON stdout | 輸出為 ASCII 安全的 JSON（`ensure_ascii`） |

以下都是**可選外掛**，不進核心：Drive 連接器的檔案級複製、agent 的排程／routines、網路、`jsonschema`（僅測試用）、以子行程呼叫 Core（預設改為行程內 import）。

工作區就是本機目錄。若要把檔案跟雲端對齊，用檔案級複製即可（不掛載、不同步資料夾）。**複製契約（append-only）：**

- 下載（雲端 → 本機）：`packs/<id>/<新版本>/`（只加新版，不改舊版）、`host-index.json`、可選的 `policy.json`。
- 上傳（本機 → 雲端）：`tickets/*.json`、`hub/*.json`（含 `_autofix.json`）只追加；若安裝或自動修改過登錄，一併上傳 `host-index.json`。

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

**`done` 的含義：** 預設只表示流程關單，不表示工作已驗過。只有契約帶 `acceptance: {required: true, evidence?: [路徑…]}` 的工人單（`open … --acceptance [--evidence PATH]`），關成 `done` 時必須有對應且存在於工作區的證據（`--evidence PATH`、或契約列出的路徑、或 `artifacts[].path`）；通過時寫入該列 log 的 `evidence`。未標的單行為不變，不另加審查。

## 3. 註冊與技能包

技能包就是 package，註冊就是安裝（`python hook install W PACK` 一行完成）：`pack.json` 是清單，`host-index.json` 是安裝紀錄。install＝登錄、remove＝取消登錄、新版並存。**不做包對包依賴宣告。** 未登錄的包不能當契約、不開工單。目錄形狀：`packs/<packId>/<version>/{pack.json, 說明檔[, domain/]}`。

兩種包：**Core 包**（有 `domain/`）登錄 `domain` = `packs/<id>/<ver>/domain`，每個 capability 一筆；**純做法包**（無 `domain/`，例如只有 `profile.md`）登錄 `{"domain":"packs/<id>/<ver>","capability_id":"<packId>","kind":"method"}`，只做檔案層檢查（不呼叫 Core）。金鑰＝`capability_id`；同一 `capability_id` 的另一版本用 `<id>@<version>`。重複＝相同 `capability_id` 且解析後路徑相同（autofix 刪除，保留第一筆）。

**一致性：** 包根目錄 `capability.json` 與 Core catalog 比對，只比對能對上的欄位：出現的 `cap.*` 引用必須存在於 catalog；純做法包的 `id` 必須等於登錄的 `capability_id`。不一致 → route（`capability_mismatch`）。其他欄位（`entryRoutes`、`operations` 等）詞彙不同，不比對。清單 `pack.json.files` 列出但不存在 → route（`pack_file_missing`）。

## 4. 設定接口（只鎖跨區欄位）

一個檔 `host-index.json`，固定：`owner`、`writer_id`、`capabilities.*.domain`、`capabilities.*.capability_id`。路徑以 `/` 書寫，hook 也接受 `\` 並正規化。其餘欄位區內自定。定位 Core 只用 `CORE_PATH` 或 `--core`。對照表預設在產品根目錄的 `policy.json`，工作區可用自己的 `policy.json` 覆寫（區內自由）。

## 5. 工單（ticket）

工人單：`tickets/<id>.json`。hub 單：`hub/<id>.json`。同一份 schema；工人單必有 `contract`，hub 單必有 `drift`。

必填：`id`、`status`（`open|in_progress|done|cancelled`）、`zone`、`owner`、`agent`、`log`。`log` **只追加**，每列含 `prev`＋`hash`。

**單一寫入者：** 只有 `ticket.agent` 可寫（`owner` 與 `hook:*` 可開單或交接）。換手**先**追加一列 `handoff_to`，**再**改頂層 `agent`。
**關閉工人單：** `close`／`append --status done` 會跑與 `check` 相同的偵測（不做 autofix、不開單）。只要有任何 **block** 層 drift（含 `core_missing`），不得改 `done`，回傳碼 2，並指出 `Fix:`。route 層不擋工人單關單。要放棄工作，用 `cancelled`（即使 check 會擋也可以）。沒有覆寫旗標。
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
