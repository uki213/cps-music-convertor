# CPS-2 サウンドROM変換

ゲームごとのXMLとCPS-2サウンドROMから、曲ごとのMIDIファイルと
QSoundサンプルのWAVファイルを生成します。MIDIはStandard MIDI Format 0、
48 PPQNです。曲の各パートは1つのMIDIトラックにまとめられますが、
MIDIチャンネルはパートごとに分かれています。

## 準備と実行

Python 3と、使用するゲームに対応したROMが必要です。ROMは用意されていません。
XMLの`<romlist archive="xmcota">`とROMファイル名に対応させ、次のいずれかに
配置してください。各ファイルはフォルダー内、ZIP直下、ZIP内の
`xmcota/`フォルダー内の順に探します。

```text
cps2/
  games/xmcota.xml
  roms/xmcota/<ROMファイル名>
  roms/xmcota.zip
```

ワークスペースのルートから実行します。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\xmcota.xml
```

同梱のゲームXMLは[xmcota.xml](./games/xmcota.xml)、
[ssf2t.xml](./games/ssf2t.xml)、[vsav.xml](./games/vsav.xml)です。
必要なROMファイル名と配置オフセットは各XMLを参照してください。

既定の出力先は次のとおりです。`<archive>`はXMLの属性値です。

| 出力 | パス |
| --- | --- |
| 曲ごとのMIDI | `cps2/midi/<archive>/<曲コード>_<曲名>.mid` |
| 元のサンプル周波数のWAV | `cps2/wav/<archive>/<bank>_<program>.wav` |
| 基準音に合わせたWAV | `cps2/wav/<archive>/instruments/<bank>_<program>.wav` |
| サンプル対応表 | `cps2/wav/<archive>/instruments.csv` |

MIDIファイル名の曲コードは16進数、曲名は英数字以外を`_`に置き換えます。
同名の出力ファイルは上書きされます。

### コマンドラインオプション

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\xmcota.xml --output-dir .\exports\xmcota
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --cc11-boost-percent 20 --volume-gamma 0.8
python .\cps2\convert_to_midi.py --help
```

| オプション | 既定値 | 説明 |
| --- | --- | --- |
| `--output-dir PATH` | `cps2/midi/<archive>/` | MIDIの出力先。WAVの出力先は変わりません。 |
| `--unity-key-reference MIDI_NOTE` | 無効 | 楽器ごとに`MIDI_NOTE - unity_key`半音を加算します。0～127。楽器表とサンプル表が必要です。 |
| `--bank-lsb-offset MIDI_VALUE` | `2` | 通常音色のBank LSBを`bank + offset`とし、0～127に制限します。符号付き整数を指定できます。 |
| `--cc11-boost-percent PERCENT` | `0` | 音量合成値に`(100 + PERCENT) / 100`を掛けます。0以上の整数を指定します。 |
| `--pan-edge-volume MULTIPLIER` | `0.8` | パン左右端での音量倍率。0.0～1.0で、`1.0`なら補正しません。 |
| `--volume-gamma GAMMA` | `0.6` | 音量のガンマ補正。正の有限数で、`1.0`なら補正しません。 |

`--unity-key-reference`は音域・調性を変える正規化であり、ゲーム本来の絶対音程を
復元する機能ではありません。不要な場合は指定せず、シーケンスのノート番号を使ってください。
以前の`--expression-offset`と`--cc11-offset`は使用できません。

## ゲームXML

基本構造は以下のとおりです。具体的なROM名、オフセット、曲コードはゲームに合わせてください。
数値は原則として10進数または`0x`付き16進数で指定します。

```xml
<game>
    <name>Game name</name>
    <driver type="cps2">capcom</driver>
    <romlist archive="example"
             instrument-table="0x7000" instrument-banks="2"
             sample-table="0x8000" sample-table-length="0x800">
        <rom type="code" offset="0x00000">sound.01</rom>
        <rom type="pcm" offset="0x000000">sample.01</rom>
    </romlist>
    <midi>
        <transpose bank="0" prg="25" value="-12" />
    </midi>
    <titlelist>
        <title code="0x01" time="2:04">Song name</title>
    </titlelist>
</game>
```

### ROMと楽器表

- `<driver type="cps2">`と`<romlist archive="...">`は必須です。
  `archive`はフォルダー名またはZIPファイル名です。
- `<rom>`の`type`はコードROMなら`code`、サンプルROMなら`pcm`、
  `offset`はそれぞれのROMイメージへの配置位置、要素の文字列はファイル名です。
  `code`は1つ以上必要です。ROM同士が重複する配置はエラーになります。
- `instrument-table`、`instrument-banks`、`sample-table`、
  `sample-table-length`は楽器・サンプル表の位置とサイズです。指定する場合は
  4つとも必要です。`instrument-banks`は正数、`sample-table-length`は
  8の正の倍数です。
- `instrument-table-format`は`linear`（既定）または`pointers`です。
  後者は楽器表がバンクへのポインターで構成される場合に指定します。
- PCM ROMの指定と4つの表属性がそろった場合にWAVを生成します。
  PCM ROMがない場合や表属性を省略した場合はWAVを生成しません。

### 曲と再生時間

`<titlelist>`には1つ以上の`<title>`を指定します。`code`は0～255の
シーケンスコードで、曲名は要素のテキストです。曲コードの重複や空の曲名は
エラーになります。

```xml
<title code="0x07" time="2:04">Savage Land (Wolverine)</title>
<title code="0x06" monomode="true">Here Comes A New Challenger!</title>
```

- `time="M:SS"`はMIDIの再生時間です。秒は`00`～`59`で指定します。
  テンポ変更を考慮して終点を計算し、それ以降のイベントを切ります。
  無限ループは終点まで展開し、演奏が早く終われば残りは無音になります。
  最後の5秒にGM Master Volume SysExによるフェードを適用します。
  5秒未満の場合は曲全体がフェード対象です。プレーヤーのSysEx対応が必要です。
- `time`省略時、無限ループは計測した曲内最長トラックの終点まで展開します。
- `monomode="true"`は全16チャンネルにMono Onを設定し、タイ中の音程変更を
  前のノートのオフと次のノートのオンで表現します。省略時または`false`は
  Poly Onで、タイ中の音程変更をピッチベンドで表現します。

## MIDI設定と優先順位

次の6要素は、いずれも`<midi>`、`<title>`、`<title>`内の`<track>`に指定できます。

| 要素 | 機能 |
| --- | --- |
| `<transpose>` | 音色ごとの半音移調 |
| `<modulation>` | ビブラートの出力方法と更新間隔 |
| `<pitch-bend>` | ピッチベンドの更新間隔 |
| `<expression>` | CC11の固定と音量のベロシティへの移動 |
| `<program-change-all-sound-off>` | プログラムチェンジ前のCC120出力 |
| `<drum-map>` | 元音色からドラム用ノート・プログラムへの変換 |

範囲の狭い設定が優先されます。

1. `<track no="1">`など番号指定トラック
2. `no`省略の`<track>`（曲内の全トラック）
3. `<title>`（その曲の全トラック）
4. `<midi>`（全曲）

トラック番号は1～16です。指定のない項目は広い範囲から継承します。
`transpose`と`drum-map`は元音色の`bank`・`prg`ごとに上書きします。
`modulation`と`pitch-bend`では、同一階層の音色別指定が全音色向け指定より
優先されますが、異なる階層では範囲の狭さが先です。例えば曲単位の全音色向け
指定は、`<midi>`の音色別指定より優先されます。`modulation`の`value`と
`advance-time`は別々に継承します。

同一階層・同一対象の同じ設定項目を重複して指定するとエラーになります。
`fixed="false"`や`value="false"`で広い範囲の真偽値を上書きできます。

```xml
<midi>
    <expression fixed="true" />
    <modulation value="false" />
    <transpose bank="0" prg="25" value="-12" />
</midi>
<titlelist>
    <title code="0x01">
        Song name
        <expression fixed="false" />
        <track no="2">
            <transpose bank="0" prg="25" value="0" />
        </track>
    </title>
</titlelist>
```

この例では曲`0x01`の全トラックでExpression固定を解除し、トラック2では
音色`bank=0, prg=25`の移調も解除します。他の曲には`<midi>`の設定が適用されます。

### `<transpose>`

```xml
<transpose bank="0" prg="25" value="-12" />
```

`bank`（0～3）と`prg`（0～127）は変換元のCPS-2音色で、どちらも必須です。
`value`は-127～127の半音数です。対象音色の選択後のノートに適用し、
音色の切り替え後は次の音色の設定を使います。ROMの曲全体・トラック単位の
移調、および`--unity-key-reference`の移調は加算されます。結果がMIDIの
ノート番号0～127の範囲外なら、そのノートは出力されません。
ドラムマップ適用中のノート番号は`<drum-map>`の`note`で決まります。

### `<modulation>`

```xml
<modulation value="false" advance-time="32" />
<modulation bank="0" prg="24" value="true" />
```

`bank`と`prg`を両方省略すると全音色、両方指定すると対象音色に適用します。
`value`または`advance-time`の少なくとも一方が必要です。

- `value="true"`はビブラートをMIDI CC1で出力します。未指定時の既定も`true`です。
- `value="false"`はCC1の代わりにピッチベンドでビブラートを生成します。
  深度とLFO速度はROMのテーブルを使用します。
- `advance-time`はピッチベンドによるビブラートの更新間隔で、正の整数ミリ秒です。
  ソースのドライバーフレーム単位に切り上げます。省略時は約16 msごとです。
  ベースピッチが変わる場合などの更新は、この間隔を待たずに出力されます。

従来形式の`<transpose bank="0" prg="24" value="0" modulation="false" />`も
同じ音色のモジュレーション設定として扱います。

### `<pitch-bend>`

```xml
<pitch-bend advance-time="32" />
<pitch-bend bank="0" prg="24" advance-time="64" />
```

ピッチベンドのフレーム更新の出力間隔を指定します。`advance-time`は必須の
正の整数ミリ秒で、ドライバーフレーム単位に切り上げます。省略時はフレームごとに
更新します。`bank`と`prg`は両方省略すると全音色、両方指定すると対象音色です。
コマンド処理などフレーム更新以外で発生するピッチベンドは、この間隔では間引きません。
ピッチベンドによるビブラートが動作し、その`<modulation>`に`advance-time`が
ある場合は、ビブラートの更新間隔が優先されます。

### `<expression>`

```xml
<expression fixed="true" />
```

`fixed`は`true`または`false`で必須です。`true`では対象トラックのCC11を
127に固定し、トラック音量・トレモロ・パン補正後の音量をノートオンの
ベロシティに反映します。`false`または未設定では音量をCC11で表し、
通常のノートオンベロシティは127です。ただしドラムマップ適用中は
`fixed`の値にかかわらず音量をベロシティに反映します。
ベロシティは発音中には変更できません。

### `<program-change-all-sound-off>`

```xml
<program-change-all-sound-off value="true" />
```

`value`は`true`または`false`で必須です。`true`では対象トラックで
プログラムチェンジを出力する前にMIDI CC120（All Sound Off）を送ります。
未設定時は`false`です。

### `<drum-map>`

```xml
<drum-map bank="1" prg="90" note="0" to="1" />
```

`bank`（0～3）と`prg`（0～127）は変換元の音色、`note`（0～127）は
固定するノート番号、`to`（0～127）は変換先プログラムです。すべて必須です。
該当音色の選択中はBank MSB 125・LSB 0と`to`のプログラムを出力し、
CC7・CC11を127に固定、音量をノートオンのベロシティに反映します。
通常音色へ切り替えると通常のバンクと音量処理に戻ります。
出力チャンネルをドラム専用チャンネルに変更する機能ではありません。

旧XML要素`<dtrack>`と`<all-sound-off>`は使用できません。それぞれ
`<drum-map>`と`<program-change-all-sound-off>`に変更してください。
`<transpose>`の旧属性`dtruck`も使用できません。代わりに`<drum-map>`を使います。

## QSoundサンプルWAV

楽器表の各bank/programエントリにつき2ファイルを出力します。複数の楽器が同じ
サンプルを参照する場合も楽器ごとにファイルを作ります。

- WAVはモノラル16-bit PCMです。元の周波数は24,038 Hzです。
- `instruments/`内のWAVは同じ波形データを使い、ヘッダーの周波数を
  `round(24038 * 2 ** ((60 - unity_key) / 12))`に変更します。
  `--unity-key-reference`の指定値とは独立しています。
- PCM ROMは16-bitワードスワップ後に読み込み、QSoundの符号付き8-bitサンプルを
  16-bit PCMへ変換します。サンプル表の範囲外の番号はサンプル0に割り当てます。
- `instruments.csv`にはbank、program、元のサンプル番号、解決後の番号、
  `unity_key`、2種類のWAVへの相対パスを記録します。
- WAVにはQSoundのループ位置や楽器エンベロープを反映しません。
  MIDI用音源やSoundFontを自動生成する機能もありません。

## 変換仕様と制限

- 通常音色のプログラムチェンジはBank MSB 124、Bank LSBは元のbankに
  `--bank-lsb-offset`を加算した値です。プログラム番号は0始まりです。
- CC7は127です。トラック音量とトレモロを`trackVolume * expression / 127`で
  合成し、boost、パン位置による補正、0～127への制限、ガンマ補正の順に処理します。
  パン補正は中央CC10=64で1.0、左右端CC10=0/126で指定倍率となり、
  その間は直線的に補間します。ガンマ補正は`round(127 * (v / 127) ** gamma)`です。
- ビブラートの既定のCC1出力は深度0を0、1～42を32、43～84を65、
  85～127を127に量子化します。ピッチベンド方式では三角波を使います。
  LFO速度の指定がない場合はインデックス100（約4.9 Hz）を使います。
- ピッチベンドを使うトラックには±18半音のピッチベンド範囲を設定します。
  デチューン、タイのポルタメント、ピッチベンド方式のビブラートを合成します。
  ピッチベンドはMIDIチャンネル単位で作用します。
- 通常のノート長は`delta * gate / 256`を整数化した値です。ゲート長0の
  ノートは同じtickでオンの直後にオフになります。通常のタイはノートを保持し、
  ポルタメントで音程を移動します。`monomode="true"`の場合は上記のように
  ノートを切り替えます。
- 曲先頭でGM Master Volumeを最大に設定します。同一値のCC7、CC11、CC1などの
  不要な重複イベントは整理して出力します。
- 解析対象はCPS-2 V1.05の音楽ドライバーと既知のコマンドテーブルです。
  未対応のROMやコマンドは正常に変換できない場合があります。
  MIDI再生時の音色はプレーヤー側の音源に依存し、QSoundの音色や
  エンベロープを自動的に再現するものではありません。
