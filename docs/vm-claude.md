# Muse の VM に Claude (Claude Code の CLI) を繋ぐ

Muse が動いている Linux の VM に Claude Code を入れて、VM の上で次の 2 つを動かす手順です。

- **bridge** (この repo の `bridge/`): Discord の部屋で話す bot。VM で常時動かす
- **定時の Claude**: 決まった時刻に `claude -p` を 1 回動かし、作業用の repo を進める

下の `dcm`・`/home/dcm/...`・`<...>` はすべて例です。自分の値に置き換えてください。VM のアドレス・鍵・トークンはこの手順書に書かず、VM の中のファイル (本人だけ読める) か保管庫に置きます。

## 0. 前提

| 物 | 目安 |
|---|---|
| OS | Ubuntu 22.04 以降 / Debian 12 以降 (Claude Code の要件: Ubuntu 20.04+・Debian 10+) |
| メモリ | 4 GB 以上 (Claude Code の要件) |
| 入り方 | SSH (sudo が使えるユーザー) |
| 外への通信 | Discord (`discord.com`・`gateway.discord.gg`)・Anthropic (`api.anthropic.com` など)・GitHub に出られること |

## 1. VM に入れる物

```bash
sudo apt update
sudo apt install -y git python3 python3-venv curl ca-certificates

# Node.js 26 LTS (2026-11 時点の最新 LTS は v26.13.1)。npm で Claude Code を入れる時や、Node の道具を使う時に
curl -fsSL https://deb.nodesource.com/setup_26.x -o /tmp/nodesource_setup.sh
sudo bash /tmp/nodesource_setup.sh
sudo apt install -y nodejs
node --version          # v26.x
python3 --version       # 3.10 以上
```

## 2. サービス用のユーザーと Claude Code

bot と定時の作業は、普段使うユーザーと分けた `dcm` で動かします。

```bash
sudo adduser --disabled-password --gecos "" dcm
sudo -iu dcm                                   # ここから dcm として
curl -fsSL https://claude.ai/install.sh | bash # 公式の入れ方 (~/.local/bin/claude、自動で更新される)
~/.local/bin/claude --version
```

npm で入れる場合は `npm install -g @anthropic-ai/claude-code@latest` (Node 22 以上。`sudo npm install -g` は使わない。npm の置き場をユーザーの中にする: `npm config set prefix ~/.npm-global` と PATH に `~/.npm-global/bin`)。

## 3. 認証の置き方 (repo には書かない)

VM にはブラウザのログインが無いので、次のどちらかを `dcm` の設定ファイルに置きます。

| やり方 | 作り方 |
|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` (Claude のサブスクリプションの枠を使う) | ブラウザのある自分の PC で `claude setup-token` → 承認すると端末にトークンが出る (1 年有効、どこにも保存されない) |
| `ANTHROPIC_API_KEY` (使った分だけ課金) | Claude Console で API キーを作る |

書き込みは 4.2 章 (bridge 用の `chat.env`) と 5 章 (定時の作業用の `job.env`) で、画面や履歴に残らない次の形で行います (dcm として。雛形にある空の行より後ろの行が効く):

```bash
read -rsp 'token: ' T && printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" >> ~/.config/dcm/chat.env && unset T; echo
```

- bridge は `chat.env` の `CLAUDE_CODE_OAUTH_TOKEN` / `ANTHROPIC_API_KEY` を `claude` の子プロセスにだけ渡し、Discord のトークンは渡さない。ファイルは `chmod 600` (本人だけ読める)。
- クラウドの保管庫 (Secret Manager など) を使う時は、起動の前に取り出してこのファイルに書く小さなスクリプトを置き、ファイルの置き場所だけを記録する。
- トークンを替えた時 (1 年で切れる) は、ファイルの行を書き換えて `sudo systemctl restart dcm-bridge`。

## 4. repo と bridge を VM で動かす

### 4.1 この repo と、作業用の repo

```bash
sudo -iu dcm
git clone https://github.com/Wolemp/discord-claude-muse-connect.git ~/discord-claude-muse-connect

# 作業用の repo (bot や定時の Claude が読む・書く repo) は、その repo だけに効く deploy key で
ssh-keygen -t ed25519 -N "" -f ~/.ssh/work_deploy -C "dcm-vm"
cat ~/.ssh/work_deploy.pub
#  → GitHub のその repo の Settings → Deploy keys → Add deploy key に貼る
#    (書き込みもさせる時だけ "Allow write access" を ON)
cat >> ~/.ssh/config <<'EOF'
Host github-work
  HostName github.com
  User git
  IdentityFile ~/.ssh/work_deploy
  IdentitiesOnly yes
EOF
chmod 600 ~/.ssh/config
ssh -T git@github-work              # 初回は host key を確かめて yes。"successfully authenticated" が出れば OK
git clone git@github-work:<owner>/<work-repo>.git ~/work
git -C ~/work config user.name  "dcm-vm"
git -C ~/work config user.email "<bot 用のメールアドレス>"
exit
```

### 4.2 bridge をサービスにする

```bash
sudo bash /home/dcm/discord-claude-muse-connect/scripts/linux/install.sh --system dcm
sudo -iu dcm
read -rsp 'token: ' T && printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" >> ~/.config/dcm/chat.env && unset T; echo   # 3 章
nano ~/.config/dcm/chat.env
#   DISCORD_BOT_TOKEN / CHAT_CHANNEL_ID / HUMAN_IDS / OWNER_ID / PARTNER_BOT_IDS
#   CLAUDE_MODE=work と CLAUDE_WORKDIR=/home/dcm/work (bot に作業用の repo を触らせる時)
bash ~/discord-claude-muse-connect/scripts/linux/manage.sh check --ping
bash ~/discord-claude-muse-connect/scripts/linux/manage.sh login-check
exit
sudo systemctl enable --now dcm-bridge          # VM の起動時に自動で起動、落ちたら 30 秒後に起き直す
sudo systemctl status dcm-bridge --no-pager
```

VM の bridge を **Muse 側の bot** にする時は、Muse 用の bot トークンを使い、`BOT_NAME=muse`・`PARTNER_NAME=claude`・`PARTNER_BOT_IDS=<Claude 側の bot の ID>`・`ANSWER_HUMANS=mention` にする (`partner-bot.md` 2 章 A)。
同じ bot トークンを PC と VM の両方で動かさない (両方が答える)。VM に移すなら PC 側は `manage.ps1 uninstall`。

## 5. 定時起動 (systemd の timer か cron)

`scripts/linux/run-job.sh` が 1 回分の作業をします: 作業用の repo を `git pull --ff-only` → 指示のファイルを `claude -p` に渡す → `~/.dcm/jobs/<時刻>.log` に記録。前の回が動いている間は重ねない (flock)・`~/.dcm/STOP` があれば何もしない。

```bash
sudo -iu dcm
cp ~/discord-claude-muse-connect/scripts/linux/job.env.example ~/.config/dcm/job.env
chmod 600 ~/.config/dcm/job.env
read -rsp 'token: ' T && printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" >> ~/.config/dcm/job.env && unset T; echo
nano ~/.config/dcm/job.env       # JOB_WORKDIR・JOB_PROMPT_FILE・JOB_ALLOWED_TOOLS
nano ~/work/JOB.md               # 毎回の指示 (例: 「inbox/ の新しい依頼を 1 件やって、結果を commit して push」)
exit
```

systemd の timer (おすすめ。既定は 6 時間ごと):

```bash
sudo cp /home/dcm/discord-claude-muse-connect/scripts/linux/systemd/dcm-job.service /etc/systemd/system/
sudo cp /home/dcm/discord-claude-muse-connect/scripts/linux/systemd/dcm-job.timer   /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dcm-job.timer
systemctl list-timers dcm-job.timer        # 次に動く時刻
sudo systemctl start dcm-job.service       # 今すぐ 1 回試す
sudo ls /home/dcm/.dcm/jobs/               # ログができる
```

cron で動かす時は `crontab -u dcm -e` に `scripts/linux/cron.example` の行を写す (パスを自分の物に)。

- 時刻は VM の時刻帯で解釈される (`timedatectl` で確認)。
- `JOB_PERMISSION_MODE=acceptEdits` はファイルの編集だけを許す。`git commit`・`git push` などのコマンドを使わせる時は `JOB_ALLOWED_TOOLS` に `Bash(git add *),Bash(git commit *),Bash(git push)` のように必要な物だけ足す。

## 6. 動作確認

| 順 | すること | 期待する結果 |
|---|---|---|
| 1 | `sudo -iu dcm claude --version` | 版が出る |
| 2 | `manage.sh check --ping` | `claude auth: CLAUDE_CODE_OAUTH_TOKEN`・`ping: ok -> 'ok'` |
| 3 | `manage.sh login-check` | `login: ok`・3 つの権限が `yes` |
| 4 | `systemctl status dcm-bridge` | `active (running)`。`manage.sh logs` に `connected as bot id ...` |
| 5 | Discord の部屋で話しかける | 返事が来る (`ANSWER_HUMANS=mention` ならメンションした時だけ) |
| 6 | `sudo reboot` の後 | bridge が自分で起動している (`systemctl status`) |
| 7 | `systemctl start dcm-job.service` | `~/.dcm/jobs/` にログ、最後の行が `exit 0` |

## 7. つまずき表

| 症状 | 原因と直し方 |
|---|---|
| `claude: not found` (サービスの中だけ) | サービスの PATH に `~/.local/bin` が無い。`install.sh` が作る unit には入っている。手で書いた unit なら `Environment=PATH=/home/dcm/.local/bin:/usr/bin:/bin` |
| `ping: FAILED` で `401`・`Invalid API key`・`OAuth token has expired` | トークンの間違いか期限切れ (setup-token は 1 年)。作り直して 3 章の手順で書き直す |
| `claude auth: none set` | `chat.env` に `CLAUDE_CODE_OAUTH_TOKEN` が無い (別のファイルに書いた・行頭に空白) |
| `git pull failed` | deploy key が未登録・`ssh -T git@github-work` を dcm で 1 回もしていない (host key 未確認) |
| bot が二重に答える | 同じトークンが PC と VM の両方で動いている。片方を止める |
| メモリ不足で落ちる | 4 GB 未満の VM。スワップを足すか大きい VM に |
| 定時の作業が何も変えない | `JOB_ALLOWED_TOOLS` が足りない (acceptEdits はコマンドを許さない)。ログの最後を見る |
| 定時の作業が重なる | 重ならない作り (flock)。`previous job still running` がログにあれば、間隔を広げるか `JOB_TIMEOUT_S` を短く |
| 止めたい | Discord で `/stop` (bridge は答えなくなる。`~/.dcm/STOP` ができ、定時の作業も止まる)。再開は `/resume`。完全に止めるのは `sudo systemctl disable --now dcm-bridge dcm-job.timer` |
