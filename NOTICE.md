# NOTICE — 同梱物と第三者ソフトウェアの扱い

## このパッケージに含まれるもの

- 変換スクリプト（`build.py`, `tools/convert_to_has.py`,
  `tools/make_x68.py`）
- ドキュメント（README.md, docs/）
- 疎通確認用サンプル（`examples/hello.s`, `examples/in.txt`）

これらは MIT ライセンスです（LICENSE 参照）。

## 含まれていないもの

以下のソフトウェアはこのパッケージに**含まれていません**。
各自で入手し、それぞれの条件に従って使ってください。

### EhBASIC 68K

- Enhanced 68k BASIC Version 3.54,
  Copyright (C) 2002-2012 Lee Davison
- ソース先頭の表記:
  > This program may be freely distributed for personal use only.
  > All commercial rights are reserved.
- 入手元 README の表記:
  > EhBASIC is copyright Lee Davison 2002 - 2012 and free for
  > educational or personal use only. For commercial use please
  > contact me … for conditions.

本ツールは、利用者が各自入手した EhBASIC ソースを手元のマシンで
変換するためのものです。変換後のソースや生成した .X は
改変版にあたるため、再配布せず個人利用の範囲で使ってください。

### HAS060.X / HLK.X

- HAS060.X: M.Kamada 氏作のアセンブラ
- HLK.X: SALT 氏作のリンカ

いずれも X68000 LIBRARY 等から各自で入手してください。
本パッケージはこれらを同梱・再配布しません。

### run68x

- Human68k CUI エミュレータ（kg68k 氏、GPLv2 or later）
- https://github.com/kg68k/run68x から各自で入手してください。
  本パッケージは run68x を同梱・再配布しません。
