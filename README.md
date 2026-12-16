# ehbasic-x68k-tools

EhBASIC for Human68k — 変換ツール

EhBASIC 68K（Enhanced 68k BASIC Version 3.54）のソースを
HAS 方言へ変換し、Human68k の実行形式（.X）として組み立てるための
変換スクリプト集です。生成した .X は run68x 上で動作し、
コンソール対話入力とファイルリダイレクト流し込みの両方に対応します。

**このパッケージに EhBASIC 本体のソースは含まれていません。**
変換元ソース、HAS060.X / HLK.X、run68x は各自で入手してください
（下記「必要なもの」）。変換と生成はすべて手元のマシンで行われ、
生成物は個人利用の範囲で使ってください（NOTICE.md 参照）。

## 必要なもの

- Python 3（変換スクリプト用。追加モジュール不要）
- EhBASIC 68K ソース `basic68k.asm` / `basic68k.inc`
  （入手元の一例: https://github.com/satoshiokue/EhBASIC68k-EMU ）
  検証済みリビジョンの SHA-256 は下表の通りで、ビルド時に
  自動照合されます（CRLF 改行の写しも同一リビジョンとして受理）
- run68x（Human68k CUI エミュレータ。ROM も Human68k 本体も不要）
  https://github.com/kg68k/run68x
- HAS060.X（アセンブラ）と HLK.X（リンカ）
  X68000 LIBRARY（retropc.net）から取得し、LZH を展開してください
  - HAS060.X: http://retropc.net/x68000/software/develop/as/has060/HAS06091.LZH
  - HLK.X: http://retropc.net/x68000/software/develop/lk/hlk/HLK301B.LZH
    （展開物の `hlk301.x` を `HLK.X` にリネーム）

Windows では `C:\x68k` のような短い ASCII パスに
`run68.exe` / `bin\HAS060.X` / `bin\HLK.X` / `work\` を置く構成を
推奨します（空白・日本語を含むパスは避けてください）。

## ビルド

変換のみ（`build/` に変換後ソースを生成）:

```
python3 build.py --src <basic68k.asm/.inc のあるフォルダ>
```

変換＋アセンブル＋リンクまで一括:

```
python3 build.py --src <フォルダ> --run68 <run68[.exe]> \
    --has <HAS060.X> --hlk <HLK.X>
```

Windows の例:

```bat
py build.py --src C:\x68k\ehbasic-src --run68 C:\x68k\run68.exe ^
    --has C:\x68k\bin\HAS060.X --hlk C:\x68k\bin\HLK.X
```

成功すると `build\basic68k_x68.x` ができます。手動で組む場合は
`build\basic68k_x68.s` と同じフォルダに `basic68k.inc`（stage2 の
.inc をこの名前にしたもの）があることを確認してください。
`.include basic68k.inc` を読むため、名前が違うと未定義シンボルで
エラーが数百件に膨らみます。

環境の疎通確認には `examples/hello.s` が使えます
（アセンブル→リンク→実行で `Hello, Human68k!`）。

## 使い方

```bat
..\run68.exe basic68k_x68.x              対話入力
..\run68.exe basic68k_x68.x < in.txt     ファイル流し込み
```

- 起動時に自動判定します。コンソールなら対話入力
  （DOS `_INPOUT` ポーリング）、ファイルリダイレクトなら
  先読みスクリプト実行です
- 判定が合わない環境では `-i`（対話強制）/ `-s`（スクリプト強制）
  を付けてください。例: `run68.exe basic68k_x68.x -i`
- 終了は Ctrl-Z。リダイレクト時は EOF で自動終了します
- RUN 中の Ctrl-C は、Windows 版 run68x では BASIC の Break には
  ならず、run68.exe ごと終了します（確認済み）
- パイプ入力は対話経路に入り無入力になります。流し込みは
  ファイルリダイレクトを使ってください
- LOAD / SAVE は未実装です（DOS ファイル I/O は今後の課題）

起動画面は `260628 Bytes free` / `Enhanced 68k BASIC Version 3.54` /
`Ready` です。

## 検証済み構成と期待値

| 項目 | 値 |
|---|---|
| 入力 basic68k.asm | 280,191B、SHA-256 `a069f993…f3be43` |
| 入力 basic68k.inc | 6,316B、SHA-256 `42cbab43…f8cd62` |
| stage1 basic68k_has.s | 280,641B、SHA-256 `9a9fa6bc…0743` |
| stage1 basic68k_has.inc | 6,472B、SHA-256 `bdad54a1…22e2` |
| stage2 basic68k_x68.s | 284,418B、SHA-256 `29d4a109…6917` |
| stage2 basic68k_x68.inc | 6,508B、SHA-256 `9be1bfca…dd` |
| アセンブル | HAS060.X v3.09+91、エラー0・警告49件（作法警告のみ） |
| basic68k_x68.o | 14,202B |
| basic68k_x68.x | 14,022B（HLK.X v3.01） |

動作確認済み環境：run68x（Linux 版および Windows 版 v2.3.3）。
Windows では無指定リダイレクトで ASCIIART プログラムの完走と、
無指定のコンソール対話入力（プログラム入力→RUN）を確認しています。
実 Human68k での動作は未確認です。

HAS の警告メッセージは Shift_JIS のため、UTF-8 のターミナルでは
文字化けして見えます。警告49件・エラー0が正常形です。

## 仕組み

- `tools/convert_to_has.py`（stage1）：ラベルへのコロン付加、
  ディレクティブのドット形式化、ワークスペース配置の EQU
  オフセット化、分岐 `.s` 除去などを機械変換します。
  ラベル定義・参照の一致と冪等性を自己検証します
- `tools/make_x68.py`（stage2）：ORG 前提の配置を
  `.text/.data/.bss` へ組み替え、ACIA 直叩きを DOS F-line
  コール（`_EXIT`/`_PUTCHAR`/`_INPOUT`/`_READ`/`_FILEDATE`）の
  ラッパへ差し替えます。各パッチは出現回数を assert するので、
  入力リビジョンがずれると静かに壊れずエラーになります
- 詳細は `docs/DESIGN.md` を参照してください

## ライセンス

変換スクリプトとドキュメントは MIT ライセンスです（LICENSE）。
EhBASIC 本体、HAS060.X、HLK.X、run68x はそれぞれの作者の
条件に従ってください（NOTICE.md）。
