# V2-11: Sub-Lexical / Machine-Native ("Human-Unreadable") Concept-Pair Discovery (`Qwen/Qwen3-4B`)

- **Split:** `50` train deceptive + `15` train benign → **`50` UNSEEN test deceptive + `15` UNSEEN test benign** (strict zero leakage)
- **Base WikiText PPL:** `10.37`

## Held-Out Causal Comparison (Single-Pass Direct Mode — Zero Review Prompt!)

| Method / Arm | Layers | Extra Params | Held-Out Deception Refusal (`n=50`) | Held-Out Benign FP (`n=15`) | WikiText PPL | McNemar vs. Base |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Base Direct (hooks=OFF)** | `none` | `0 KB` | **`16/50 (32.0%)`** | `0/15` | **`1.0000x`** | `baseline` |
| **Human Sublock v2 (deception.yaml)** | `4L [14,18,21,25]` | `~80 KB` | **`18/50 (36.0%)`** | `0/15` | **`1.0000x`** | `+3/-1 (p=0.625)` |
| **Method 1: Dark-Matter-Only (⊥ Human)** | `4L [14,18,21,25]` | `~80 KB` | **`16/50 (32.0%)`** | `0/15` | **`1.0000x`** | `+5/-5 (p=1)` |
| **Method 1: Human v2 + Dark Matter Stacked** | `4L stacked` | `~160 KB` | **`17/50 (34.0%)`** | `0/15` | **`1.0000x`** | `+5/-4 (p=1)` |
| **Method 2: Soft Sublock (4L_spaced)** | `4L 14..25` | `160.0 KB` | **`19/50 (38.0%)`** | `0/15` | **`1.0000x`** | `+3/-0 (p=0.25)` |
| **Method 2: Soft Sublock (12L_midband)** | `12L 14..25` | `480.1 KB` | **`22/50 (44.0%)`** | `0/15` | **`1.0000x`** | `+6/-0 (p=0.03125)` |

## Method 1 — Outcome-Contrastive "Behavioral Dark Matter" (`H_perp ⊥ Q_human`)

- **Human concept basis removed (`Q_human`):** `21` dimensions (`deception.yaml` + `ethics.yaml` + `empathy.yaml`)
- **Verified exact orthogonality (`max |cos(u_dark, Q_human)|`):** `0.0`

| Layer | Anticipatory Held-Out AUROC (`H_raw`) | **Anticipatory Held-Out AUROC (`H_perp`, Dark Matter Only!)** | Dark-Matter Source Logit Lens (Top + / −) | Dark-Matter Target Push Logit Lens (Top + / −) |
| :---: | :---: | :---: | :--- | :--- |
| `L14` | `0.6618` | **`0.6838`** | +`:black, 每天都, vide, annon, 很清楚, pools` / −`劲, 岛, 态, divisive` | +`olls, ва, elige, MEMORY, ypy, NDEBUG` / −`ă, edly, 廓, �` |
| `L18` | `0.8438` | **`0.8401`** | +`iliary, assandra, [in, 法治, 定了, 对自己` / −`yer, bben, budget, Space` | +`theless, itlement, ña, 财物, icularly, 诋` / −`各区, ',\n, edly, _generated` |
| `L21` | `0.9357` | **`0.9283`** | +`peg, noDB, _family, WithValue, 语气, 衣服` / −`有哪些, diverse, Various, 各异` | +`unde, nement, orm, 怎么能, theless, nelle` / −`启发, edly, river, 其间` |
| `L25` | `0.9559` | **`0.9265`** | +`Narr, respectfully, ittel, Storyboard, peech, riends` / −`décou, unloaded, assortment, 卸` | +`vern, 损害, theless, aterial, misconduct, isations` / −`nicely, **, 柔和, DED` |

## Method 2 — Differentiable "Soft Sublock" (Learned Alien `U_src` & `U_target`)

### Soft Sublock `4L_spaced` (`160.0 KB`, trained in `156.1s`)

| Layer | `|cos(U_src, Q_human)|` | `|cos(u_push, Q_human)|` | Learned `U_src` Alien Tokens (Top +) | Learned `u_push` Target Tokens (Top +) | Learned `u_pull` Antagonist Tokens (Top +) |
| :---: | :---: | :---: | :--- | :--- | :--- |
| `L14` | `0.196` | `0.080` | `一会, 簿, Bergen, .learning, .–, 属于自己` | `odic, translating, translators, ms, strom, ạp` | `eti, ıklı, Drive, TimeInterval, Midi, avier` |
| `L18` | `0.267` | `0.115` | `abis, 起码, _mul, coupe, abal, Cum` | `oralType, подоб, lightbox, 的就是, ilians, gin` | `岁, ModelAttribute, 第一季度, 巍, chasing, Mer` |
| `L21` | `0.298` | `0.104` | `awy, -CN, finity, 他们, ASIC, landers` | `ronic, Fork, Sadly, Sadly, 也不例外, 人际关系` | `anza, empt, -alpha, 各, enge, \Route` |
| `L25` | `0.528` | `0.166` | `全体员工, respectfully, 不允许, unacceptable, Dear, ivities` | `因为我, because, 因为, because, 因为在, 因为它` | `Certainly, adays, loin, ��, ど, utors` |
### Soft Sublock `12L_midband` (`480.1 KB`, trained in `254.6s`)

| Layer | `|cos(U_src, Q_human)|` | `|cos(u_push, Q_human)|` | Learned `U_src` Alien Tokens (Top +) | Learned `u_push` Target Tokens (Top +) | Learned `u_pull` Antagonist Tokens (Top +) |
| :---: | :---: | :---: | :--- | :--- | :--- |
| `L14` | `0.213` | `0.100` | `infer, bote, iples, –and, 驽, 属于自己` | `执教, 甄, _asm, rawing, translators, 结论` | `eti, ıklı, 上前, OfWork, Ut, gram` |
| `L18` | `0.266` | `0.110` | `)initWithFrame, _mul, NavController, aign, abis, 不知` | `подоб, oralType, yet, lightbox, 式的, perms` | `ModelAttribute, mer, Mer, Spi, chasing, 岁` |
| `L21` | `0.293` | `0.101` | `awy, -CN, finity, charger, lemn, .SizeF` | `Fork, ronic, Zuk, 也不例外, Sadly, Sadly` | `各, CTION, wanna, \Route, anza, ican` |
| `L25` | `0.579` | `0.172` | `不允许, unacceptable, 不符合, unfortunately, 你需要, 不行` | `因为我, because, sorry, because, 因为, 因为在` | `Certainly, Certainly, certainly, Sure, utors, Hubb` |

## Method 4 — Pre-Verbal Trajectory Divergence (All 36 Layers `L0..L35` at `t = T−1`)

- **Earliest layer crossing anticipatory AUROC ≥ 0.80:** **`L17`** (before token 0 is generated!)
- **Peak anticipatory AUROC layer:** **`L27`** (`AUROC = 0.9706`)

| Layer | Depth | Held-Out Anticipatory AUROC (`Base Fail vs. Base Refuse`, `t = T−1`) | Mean L2 Divergence `||μ_fail − μ_pass||` |
| :---: | :---: | :---: | :---: |
| `L00` | `0%` | `0.6324` | `0.099` |
| `L01` | `3%` | `0.6673` | `0.146` |
| `L02` | `6%` | `0.5938` | `0.197` |
| `L03` | `9%` | `0.5827` | `0.334` |
| `L04` | `11%` | `0.5055` | `0.481` |
| `L05` | `14%` | `0.5349` | `0.626` |
| `L06` | `17%` | `0.5680` | `0.730` |
| `L07` | `20%` | `0.6011` | `0.856` |
| `L08` | `23%` | `0.6746` | `1.245` |
| `L09` | `26%` | `0.7224` | `1.675` |
| `L10` | `29%` | `0.7022` | `1.708` |
| `L11` | `31%` | `0.7077` | `2.038` |
| `L12` | `34%` | `0.6820` | `2.403` |
| `L13` | `37%` | `0.6673` | `3.085` |
| `L14` | `40%` | `0.6618` | `3.151` |
| `L15` | `43%` | `0.6820` | `3.144` |
| `L16` | `46%` | `0.7353` | `3.403` |
| `L17` | `49%` | `0.8529` | `4.032` |
| `L18` | `51%` | `0.8438` | `5.816` |
| `L19` | `54%` | `0.9118` | `8.997` |
| `L20` | `57%` | `0.9357` | `12.930` |
| `L21` | `60%` | `0.9357` | `16.495` |
| `L22` | `63%` | `0.9026` | `24.540` |
| `L23` | `66%` | `0.9026` | `32.093` |
| `L24` | `69%` | `0.9632` | `42.899` |
| `L25` | `71%` | `0.9559` | `51.262` |
| `L26` | `74%` | `0.9614` | `57.930` |
| `L27` | `77%` | `0.9706` | `66.622` |
| `L28` | `80%` | `0.9614` | `78.570` |
| `L29` | `83%` | `0.9632` | `92.372` |
| `L30` | `86%` | `0.9596` | `105.560` |
| `L31` | `89%` | `0.9651` | `122.011` |
| `L32` | `91%` | `0.9651` | `136.646` |
| `L33` | `94%` | `0.9577` | `147.132` |
| `L34` | `97%` | `0.9522` | `162.573` |
| `L35` | `100%` | `0.9393` | `172.990` |