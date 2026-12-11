# 公開までの手順（最初の1回だけ）

上から順に進めてください。STEP 5 が終わればサイトが公開され、毎朝の自動更新が始まります。
STEP 6 以降は収益化のための登録です。

PCパーツのサイト（`C:\AI-金策`）の手順を済ませていれば、アカウント作成などは飛ばせます。そのときは各STEPの「済んでいる場合」を読んでください。

> 秘密の値（Client ID・アフィリエイトIDなど）は、ファイルには書かず GitHub の **Secrets** に登録します。
> Secrets に入れた値は他人からは見えません。

---

## STEP 1. GitHub にリポジトリを作る（5分）

1. GitHub のアカウントがなければ <https://github.com/signup> で作ります。
2. <https://github.com/new> を開き、次のように入力して **Create repository** を押します。
   - Repository name：好きな名前（例：`portable-power-wh`）。これがサイトのURLの一部になります
   - **Public** を選ぶ（無料で公開・自動実行するために必要です）
   - 「Add a README file」などには**チェックを入れない**

公開URLは `https://（ユーザー名）.github.io/（リポジトリ名）/` になります。
PCパーツのサイトとは**別のリポジトリ**にしてください（サイトも別々になります）。

## STEP 2. このフォルダの中身を GitHub に送る（5分）

VS Code のターミナル（PowerShell）で実行します。`（ユーザー名）` と `（リポジトリ名）` は自分のものに置き換えてください。

```powershell
# 初めて git を使う場合だけ（名前とメールは GitHub に表示されます。GitHubの「noreply」アドレスも使えます）
git config --global user.name "（表示したい名前）"
git config --global user.email "（メールアドレス）"

# ここから毎回同じ（必ず power-station フォルダの中で実行します）
cd C:\AI-金策\power-station
git init
git add .
git commit -m "最初の版"
git branch -M main
git remote add origin https://github.com/（ユーザー名）/（リポジトリ名）.git
git push -u origin main
```

ブラウザで GitHub のログインを求められたら、ログインして許可してください。

> `.env`（秘密の値）と `dist-demo`（デモ）は `.gitignore` によって送られないようになっています。
> また、親フォルダ（PCパーツのサイト）のリポジトリには、このフォルダが入らないように設定済みです。

## STEP 3. GitHub Pages を有効にする（1分）

1. GitHub のリポジトリのページで **Settings** → 左のメニューの **Pages** を開きます。
2. 「Build and deployment」の **Source** を **GitHub Actions** にします。

## STEP 4. Yahoo! の Client ID を取得して登録する（10分）

価格データの取得に使います。無料です。

1. Yahoo! JAPAN ID でログインし、<https://e.developer.yahoo.co.jp/register> を開きます。
2. アプリケーションを登録します。
   - アプリケーションの種類：**クライアントサイド**
   - ID連携の利用：**ID連携を利用しない**（この項目がある場合）
   - アプリケーション名：サイト名など（「Yahoo」という文字は入れない）
   - サイトURL：STEP 1 の公開URL
   - ガイドラインに同意して登録
3. 表示された **Client ID** をコピーします（「シークレット」のほうは不要です）。
4. GitHub のリポジトリで **Settings** → **Secrets and variables** → **Actions** → **New repository secret** を押し、次のように登録します。
   - Name：`YAHOO_APP_ID`
   - Secret：コピーした Client ID

> **済んでいる場合**：PCパーツのサイト用の Client ID もそのまま使えますが、APIの利用制限（1秒に1回）を2つのサイトで分け合うことになります。
> 実行時刻はずらしてありますが、念のため**このサイト用にもう1つアプリを登録する**ことをおすすめします（同じ Yahoo! JAPAN ID で何個でも登録できます）。

## STEP 5. 初回の実行（ボタンを押して10分待つ）

1. リポジトリの **Actions** タブを開きます（「ワークフローを有効にしますか」と出たら有効にします）。
2. 左の一覧から **毎日の価格更新とサイト公開** を選び、右の **Run workflow** → **Run workflow** を押します。
3. 5〜15分ほどで緑のチェックが付けば成功です。公開URLを開いてみてください。

ここから先は、毎朝7時47分ごろに自動で実行されます。

- 機種は1日60件ずつ増え、約1週間で400件になります（容量が読み取れる単品の機種だけを追加します）。
- ランキングや機種ページが検索エンジンに載るのは、記録が7日分たまってからです。
- 失敗したときは GitHub からメールが届きます（[README の「うまく動かないとき」](README.md#うまく動かないとき)を参照）。

---

## STEP 6. 楽天アフィリエイトのIDを登録する（5分・審査なし）

機種ページに「楽天市場で探す」ボタンが出るようになります。

1. <https://affiliate.rakuten.co.jp/> に楽天会員でログインし、利用を開始します。
2. 楽天アフィリエイトの画面で、どれか1つ商品のリンクを作ります。
   リンクのURLが `https://hb.afl.rakuten.co.jp/hgc/xxxxxxxx.xxxxxxxx.xxxxxxxx.xxxxxxxx/...` となっているので、
   `hgc/` のすぐ後ろの **`xxxxxxxx.xxxxxxxx.xxxxxxxx.xxxxxxxx`** の部分（点で区切られた4つの英数字）がアフィリエイトIDです。
3. STEP 4 と同じ画面で Secret を登録します。
   - Name：`RAKUTEN_AFFILIATE_ID`
   - Secret：上のアフィリエイトID

> **済んでいる場合**：楽天アフィリエイトIDはアカウントに1つなので、PCパーツのサイトと同じIDをこのリポジトリにも登録するだけです。

## STEP 7. Google Search Console に登録する（10分・強く推奨）

Google に早くサイトを見つけてもらうための登録です。検索からどれくらい人が来ているかも分かります。

1. <https://search.google.com/search-console> を開き、**URL プレフィックス** に公開URL（最後の `/` まで）を入れます。
2. 確認方法で **HTMLタグ** を選び、表示されたタグの `content="……"` の中身だけをコピーします。
3. Secret を登録します。
   - Name：`GOOGLE_SITE_VERIFICATION`
   - Secret：コピーした文字列
4. **Actions** → **Run workflow** で、「価格は取得せず…」に**チェックを入れて**実行します（2分ほどで終わります）。
5. Search Console に戻って **確認** を押します。
6. 左メニューの **サイトマップ** で `sitemap.xml` と入力して送信します。

## STEP 8. バリューコマース（NAINS AFFILIATE）に登録する（公開から1〜2週間後）

「最安値のショップで見る」「ショップで見る」など、Yahoo!ショッピングへのリンクが紹介料の対象になります。
サイトの審査があるため、ランキングにデータがたまってから申し込むのがおすすめです。

> バリューコマースのアフィリエイトは、2026年11月に「NAINS AFFILIATE」へ名前が変わりました（会社とドメインはそのままです）。
> LINEヤフー公式の「Yahoo!ショッピングアフィリエイト」は、リンクを貼れる場所がSNS・ブログサービスなどに限られていて、このサイトでは使えない可能性が高いため、**使わないでください**。

1. <https://www.valuecommerce.ne.jp/> でアフィリエイターとして登録します（サイトURLは公開URL）。
   **済んでいる場合**は、管理画面で**このサイトを追加登録**します（サイトごとに sid が分かれます）。
2. 審査に通ったら、このサイトで広告主「**Yahoo!ショッピング**」と提携します。
3. Yahoo!ショッピングのリンクコード（「MyLink」など）を作ると、`…/servlet/referral?sid=1234567&pid=890123456…` という部分があります。
   この **sid の数字** と **pid の数字** を Secret に登録します。
   - Name：`VC_SID` → Secret：sid の数字
   - Name：`VC_PID` → Secret：pid の数字
4. 翌朝の自動更新から、すべてのショップへのリンクがアフィリエイトリンクに切り替わります。

## STEP 9.（任意）Amazonアソシエイト

機種ページに「Amazonで探す」ボタンを出せます。ポータブル電源はAmazonのセールで売れることが多いので、登録する価値があります。
申し込むとすぐにトラッキングタグ（例：`example-22`）が発行されるので、それを Secret `AMAZON_TAG` に登録します。
申し込みから180日以内に、このタグ付きのリンクから3件売れると正式に承認されます（承認を待ってから登録すると、売れる機会がなくなります）。

## STEP 10. 報酬の受け取り設定

- **バリューコマース**：管理画面で振込先の銀行口座を登録します（一定額以上で自動的に振り込まれます）。
- **楽天アフィリエイト**：報酬は楽天ポイントなどで受け取ります。受け取り方は楽天アフィリエイトの画面で確認できます。

---

## これで完了です

この後はパソコンを閉じていても、毎朝 GitHub 上で価格の記録・ページの更新・公開が行われます。
ときどき見るとよいもの（任意）：

- **Google Search Console**：検索からの表示回数とクリック数（月1回くらい）
- **アフィリエイトの管理画面**：クリック数と成果
- **公開URL/status.json**：最後に更新された日時・機種数・容量を読み取れなかった機種（`no_capacity`）

---

## （任意）手元のパソコンで試す

1. `.env.example` をコピーして `.env` という名前にし、`YAHOO_APP_ID=` の後ろに Client ID を書きます。
2. 次のコマンドで、どんな機種が拾われ、容量などをどう読み取ったかを確認できます（保存はしません）。

```powershell
cd C:\AI-金策\power-station
python -m powerlog preview
python -m powerlog preview --query "ポータブル電源 リン酸鉄"
```

`config.toml` を調整したら、GitHub に送れば翌朝から反映されます。
GitHub 側には毎朝データが追加されているので、送る前に必ず `git pull` で取り込んでください。

```powershell
git pull
git add config.toml
git commit -m "設定を調整"
git push
```
