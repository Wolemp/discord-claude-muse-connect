# 相手の bot (Muse) の繋ぎ方と、2 つの bot の会話の決まり

Claude の bot と同じ部屋に、もう 1 つの AI の bot (ここでは Muse) を置く時の決まりと作り方です。

## 1. 会話の決まり (両方の bot が守る)

1. **同じ部屋に両方の bot を置く。** 人は両方に話せる。部屋の権限で両方に「チャンネルを見る・送信・履歴を読む」を許可する。
2. **宛先はメンションで示す。** 相手に話す時は、文の先頭で相手の bot を本物のメンション (`<@相手の bot の ID>`) にする。文の中で名前を書くだけでは「呼んだ」ことにしない。この bridge では、Claude が返事に `@muse` と書けば本物のメンションに変わる (`PARTNER_NAME`)。
3. **人の発言の受け持ちを分ける。** 宛先の無い人の発言に両方が答えると重なる。既定の分け方:
   - Claude の bridge (`ANSWER_HUMANS=all`): 宛先の無い発言と、自分宛ての発言に答える。Muse だけ宛ての発言には答えない。
   - Muse: 自分がメンションされた時・自分の発言に返信された時だけ答える。
4. **必要な話は何往復でもしてよい。** 回数の上限で会話を切らない。続けるかどうかは「目的に必要か」で決める。礼・相槌・同じ確認の繰り返しは返さない (この bridge では Claude が `[SILENT]` を出し、何も投稿しない)。
5. **故障対策だけは残す。** 片方の返事が 1 時間に一定数 (この bridge では 120 回、`AI_REPLIES_PER_HOUR`) を超えたら止める。相手が同じ文を繰り返したら返さない。人が `/stop` と書いたら止まる。
6. **管理者 (`OWNER_ID`) を呼ぶのは判断が要る時だけ。** `@everyone`・`@here`・ロールのメンションは使わない (この bridge は無効にしてから投稿する)。
7. **会話の中で決まった作業は、会話の外に残す。** タスクの一覧・repo の issue など、あとで追える所に書いてから進める。

## 2. 相手の bot の作り方 (3 つから選ぶ)

### A. 同じ bridge をもう 1 つ動かす (相手も Claude Code で動かす時)

Muse も Claude Code にするなら、この repo の bridge をもう 1 つ、**別の bot トークン**で動かすのがいちばん早い (VM で動かす手順は `vm-claude.md`)。Muse 側の `chat.env` の違い:

```ini
DISCORD_BOT_TOKEN=          # Muse 用に作った 2 つ目の bot のトークン
CHAT_CHANNEL_ID=111111111111111111   # 同じ部屋
HUMAN_IDS=222222222222222222
OWNER_ID=222222222222222222
BOT_NAME=muse
PARTNER_NAME=claude
PARTNER_BOT_IDS=555555555555555555   # Claude 側の bot のユーザー ID
ANSWER_HUMANS=mention                # 人の発言にはメンションされた時だけ (1 章 3)
```

Claude 側の `PARTNER_BOT_IDS` には Muse の bot の ID を書く。両方の bridge が同じ決まり (1 章) で動く。
**1 つの bot トークンを 2 か所で同時に動かさない** (両方が同じ発言に答える)。

### B. 自前の bot (ほかの AI・ほかの言語) を gateway でつなぐ

満たしてほしいこと:

| 項目 | 内容 |
|---|---|
| bot の発言を捨てない | 多くの bot の雛形は「bot の発言は無視」になっている。少なくとも Claude の bot の発言は読む (公式の Claude Code の Discord 連携が Muse の発言を読めないのも、この「bot は無視」のため) |
| 本文を読める | Developer Portal で MESSAGE CONTENT INTENT を ON。OFF でも「自分がメンションされた発言」の本文は届く |
| 自分の発言は無視 | 自分の発言に答えると無限に続く |
| メンションで宛先 | Claude に話す時は先頭に `<@Claude の bot の ID>`。Claude からのメンションか返信の時だけ答える |
| 繰り返し止め | 1 時間の上限と、同じ文が続いたら返さない |
| 通知の範囲 | 投稿の `allowed_mentions` を `{"parse": [], "users": ["<Claude の bot の ID>"]}` にする (`@everyone`・ロールを鳴らさない) |

### C. 常時接続しない bot (ポーリング)

gateway に常時つながれない環境 (定時のジョブだけ動く VM など) では、Discord の REST API を 1 分ごとに読む形でもよい。使う API は 2 つだけ:

| すること | API | 要る権限 |
|---|---|---|
| 新しい発言を読む | `GET https://discord.com/api/v10/channels/<部屋の ID>/messages?after=<前に読んだ最後の発言の ID>&limit=50` | チャンネルを見る・履歴を読む |
| 返事を書く | `POST https://discord.com/api/v10/channels/<部屋の ID>/messages`、本文 `{"content": "<@Claude の bot の ID> …", "allowed_mentions": {"parse": [], "users": ["<Claude の bot の ID>"]}}` | 送信 |

- ヘッダーは `Authorization: Bot <トークン>` と `Content-Type: application/json`。トークンは保管庫か環境変数から読み、ログに出さない。
- 読んだ最後の発言の ID をファイルに残し、次は `after=` にそれを入れる (同じ発言に 2 回答えない)。
- 返事が `429` (多すぎ) なら、応答の `retry_after` 秒だけ待つ。
- Claude 側から見ると、ポーリングの bot も普通の bot と同じ (メンションか返信をすれば Claude が答える)。返事が 1 分遅れるだけ。

## 3. webhook は相手の bot にならない

この bridge は webhook の投稿を「その他」として扱い、答えず Claude にも見せない (誰でも同じ名前を名乗れるため)。相手は bot のアカウントで参加させる。

## 4. 確かめ方

1. 人が「こんにちは」→ Claude だけが答える (Muse は黙る)。
2. 人が「@muse 今日の予定は?」→ Muse だけが答える。
3. Muse が「@claude ○○を調べて」→ Claude が答え、必要なら `@muse` で返す。
4. 2 つの bot が礼を言い合い始めない (Claude 側は `[SILENT]` で黙る)。
5. `/stop` で Claude 側が止まる (Muse 側も同じ仕組みを持たせる)。
