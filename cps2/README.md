# CPS-2 サウンドROMからMIDIへの変換

この変換ツールは、ゲームごとのXMLファイルからCPS-2のコードROMと曲名を
読み込み、Standard MIDI Format 0のファイルを生成します。曲ごとの出力は単一トラックに
まとめますが、各パートのMIDIチャンネルとイベント、テンポ情報は保持します。

- ROMファイル: `roms/<archive>/`
- ゲーム情報XML: `games/`
- 生成するMIDIファイル: `midi/<archive>/`
- 生成するQSoundサンプルWAV: `wav/<archive>/`

## 使い方

ワークスペースのルートフォルダーから、Python 3で次のように実行します。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\xmcota.xml
```

出力先は `cps2/midi/<archive>/` です。出力先を変更する場合は
`--output-dir` を指定します。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\xmcota.xml --output-dir .\exports\xmcota
```

既定ではシーケンスに記録されたノート番号をそのまま出力し、`unity_key`による
移調は行いません。必要な場合だけ `--unity-key-reference` を指定すると、
サンプルの `unity_key` が指定したMIDIノート番号になるよう楽器ごとに移調します。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --unity-key-reference 60
```

CC11を相対的に増やすには`--cc11-boost-percent`を指定します。例えば`20`なら
Expression合成値を1.2倍します。
結果は0～127へクランプされます。既定値は`0`（変更なし）です。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --cc11-boost-percent 20
```

パン位置に応じたCC11補正は既定で有効です。`--pan-edge-volume`に1.0未満の
倍率を指定します。既定値は`0.8`です。指定した倍率が左右端
（CC10=0/126）で適用され、中央（CC10=64）との間は直線的に補間されます。
例えば`0.7`なら、左右端でCC11を0.7倍にします。`1.0`は補正なしです。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --pan-edge-volume 0.7
```

CC11（Expression）の減衰カーブを補正するガンマ値は`--volume-gamma`で変更できます。
既定値は`0.6`で、CC11値`v`を`round(127 * (v / 127) ** gamma)`に変換します。
`1.0`を指定すると補正しません。正の有限値を指定してください。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --volume-gamma 0.8
```

プログラムチェンジのBank LSBに加算する場合は、`--bank-lsb-offset`
を指定します。既定値は`2`で、`bank + offset`を0～127へクランプします。
Bank MSBは124のままです。

音色ごとのノート移調は、ゲームXMLの`<midi>`内に`<transpose>`を指定します。
`bank`はCPS-2側のバンク番号（0～3）、`prg`は0始まりのプログラム番号（0～127）、
`value`は半音単位の移調量です。例えば`value="-12"`は対象音色を1オクターブ下げます。

```xml
<midi>
    <transpose prg="25" bank="0" value="-12" />
</midi>
```

一致するバンクとプログラムのプログラムチェンジ以降の音符だけに適用されます。
指定値を加算した結果がMIDIノート番号の範囲（0～127）外になる音符は出力されません。
曲やトラックだけに適用する場合も同じ`<transpose>`を指定できます。
ドラム音色への変換には
`<drum-map>`を指定します。`bank`と`prg`は変換元の音色、`note`は鳴らすノート番号、
`to`は変換先のProgramです。`note`と`to`は0～127で、変換時はMSB 125・LSB 0と
`to`で指定したProgramを出力します。CC7とCC11は127に固定し、音量変化はノートの
ベロシティに反映します。

```xml
<title code="0x19">
    Credits Roll
    <track no="1">
        <drum-map prg="90" bank="1" note="0" to="0" />
    </track>
</title>
```

ROMコマンドの`0x0A`（グローバル移調）は、その時刻以降の曲内すべてのトラックに適用し、
`0x0B`（トラック移調）はコマンドを含むトラックだけに適用します。

音色ごとのビブラート出力先は、ゲームXMLの`<midi>`内に`<modulation>`を指定します。
`value="false"`にするとCC1を使わず、ROMの深度・LFO速度に基づくピッチベンドで
ビブラートを出力します。速度指定がない場合は速度インデックス100（約4.9 Hz）を使います。
任意の`advance-time`は正のミリ秒値で、ビブラートのピッチベンド更新間隔を指定します。
省略時は従来どおり約16msごとに計算し、ソースフレーム単位に切り上げて適用します。
`true`または未指定の場合は従来どおりCC1を使います。

```xml
<midi>
    <modulation prg="24" bank="0" value="false" advance-time="32" />
</midi>
```

`bank`はCPS-2側のバンク番号（0～3）、`prg`は0始まりのプログラム番号（0～127）です。
上の例ではビブラートの更新間隔を32ms（ソースフレーム2回分）にします。タイやポルタメント
などのベースピッチ変化、音色切替時のピッチベンドはこの間隔で間引きません。
ピッチベンドはチャンネル単位で作用するため、そのチャンネルの音に適用されます。
既存の`<transpose>`に`modulation="false"`を併記する形式も同じ設定として扱います。

グローバルな既定値は、`bank`と`prg`を省略した`<modulation>`で指定できます。
未設定のすべての音色へ適用され、同じ階層の個別設定が優先されます。

```xml
<midi>
    <modulation advance-time="32" />
    <modulation prg="24" bank="0" value="false" advance-time="32" />
</midi>
```

## XMLとROMの配置

XMLの `<romlist>` には `archive` 属性を指定し、ROMごとに `type`、`offset`、
ファイル名を記述します。`type="code"` のROMは
`cps2/roms/<archive>/` から読み込まれ、指定されたオフセットに配置して
コードROMイメージを構成します。`type="pcm"` のROMも同じフォルダーから読み込み、
QSoundサンプルのWAV出力に使用します。`<romlist>` には音源メタデータとして
`instrument-table`、`instrument-banks`、`sample-table`、
`sample-table-length` も指定します。これらはコードROM内の楽器表とサンプル情報表の
位置・サイズです。通常の連続した楽器表は既定の形式で読み込みます。
別バンクへのポインターを持つ形式では、`instrument-table-format="pointers"` を指定します。

## QSoundサンプルWAV

変換時に、楽器表の各bank/programエントリについてWAVを2ファイル出力します。
複数の楽器が同じサンプルを参照する場合も、楽器ごとに別々のファイルを作成します。
元のヘッダー周波数のWAVは`cps2/wav/<archive>/<bank>_<program>.wav`、
`unity_key`に合わせて周波数を調整したWAVは
`cps2/wav/<archive>/instruments/<bank>_<program>.wav`に出力します。
両フォルダーには同じファイル名のWAVが同数作られます。`instruments.csv` にはMIDIの
バンク・プログラム番号、サンプル番号、`unity_key`、両方の出力先を記録します。

WAVはモノラル、16-bit PCM、24,038 Hzです。CPS-2のPCM ROM配置に合わせた
16-bitワードスワップを行い、サンプル情報表の開始・終了位置から波形を抽出します。
このWAV出力は波形データの抽出であり、QSoundのループ位置や音量エンベロープは
WAVに反映しません。サンプル表の範囲外を指す楽器番号は、QSoundの既知の解析動作に
合わせてサンプル0へ割り当てます。XMLに楽器表・サンプル表のメタデータがない場合は
抽出を明示的にスキップします。対応するROMとテーブル情報のあるX-Men: Children of
the Atom、Super Street Fighter II Turbo、Vampire Saviorを収録しています。

`<titlelist>` には、変換する各曲のシーケンスコードと表示名を記述します。
`monomode="true"`を指定した曲では、タイ中の音程変更をピッチベンドではなく、
同じtickで前のノートをオフにして次のノートをオンにするモノフォニックなノート切替として出力します。
そのためピッチの滑らかな移行はなく、ノートごとに再発音されます。また、この曲の全16
MIDIチャンネルにはMono Onモードを設定します。省略時または`false`の場合は、
タイ中の音程変更をピッチベンドで出し、全16チャンネルをPoly Onモードにします。

```xml
<title code="0x06" monomode="true">Here Comes A New Charenger!</title>
<title code="0x07" time="2:04">Savage Land (Wolverine)</title>
```

`<transpose>`、`<modulation>`、`<pitch-bend>`、`<expression>`、
`<program-change-all-sound-off>`、`<drum-map>`は、いずれも`<midi>`（全曲）、
`<title>`（その曲）、`<title><track>`（そのトラック）に指定できます。
`<track no="5">`は1始まりのトラック番号を指定し、`no`を省略すると
曲内の全16トラックが対象です。設定項目ごとに、
番号指定の`<track>`、`no`省略の`<track>`、`<title>`、`<midi>`の順に優先します。
`transpose`と`drum-map`は同じ`bank`・`prg`に対して上書きします。
`modulation`と`pitch-bend`では、同じ階層の音色別指定が全音色向け指定より
優先されますが、異なる階層では階層の優先順位が先です。
例えば曲の全音色向け指定は`<midi>`の音色別指定より優先されます。
`value`と`advance-time`は別々の設定項目として継承します。
同じ階層・同じ対象に同じ設定項目を重複指定するとエラーになります。
`fixed="false"`や`value="false"`で上位階層の設定を解除できます。
旧名称の`<dtrack>`と`<all-sound-off>`は使用できません。それぞれ
`<drum-map>`と`<program-change-all-sound-off>`に変更してください。

```xml
<title code="0x06" monomode="true">
    Here Comes A New Charenger!
    <expression fixed="true" />
</title>

<title code="0x07" time="2:04">
    Savage Land (Wolverine)
    <track no="6">
        <program-change-all-sound-off value="true" />
    </track>
</title>
```

`<expression fixed="true" />`では、対象トラックのCC11を曲全体で127に固定します。
トラック音量、トレモロ、パン位置に由来する音量はノートオンのベロシティへ反映します。
これによりCC11のイベント数を増やさず、音量はベロシティで制御できます。
`<program-change-all-sound-off value="true" />`では、対象トラックでプログラムチェンジを発行する前に
MIDI CC120（All Sound Off）を出力します。

`time="M:SS"`を指定すると、MIDIの再生時間を指定時間にします。
無限ループの曲では指定時間までループを展開し、それ以降のイベントは出力しません。
通常トラックの演奏が指定時間より早く終わる場合、残りは無音になります。
テンポ変更がある曲ではテンポイベントを考慮して指定秒数とMIDI tickを変換します。
指定時間が5秒以上の場合は、GM Master Volume Sysexを使い、最後の5秒を
指数カーブ（24段階）でフェードアウトします。5秒未満なら曲の全体をフェードします。

[xmcota.xml](./games/xmcota.xml) はXMLの記述例です。

## 変換内容と制限

MIDIの分解能は48 PPQN、ノートオンのベロシティは127です。テンポ、プログラム
チェンジ、トラック音量、Expression、パンは、MIDIで表現できる範囲で出力します。
GM Master Volumeは各MIDIファイルの先頭で127（最大）に設定します。
`0x1A`は音量イベントとしては出力せず、ピッチベンド・ビブラート時のLFO速度として使います。
トラック音量（`0x07`）とトレモロ深度（`0x1C`）はCC11へ出力します。
トラック音量とトレモロは
`trackVolume * expression / 127`として合成し、プログラムチェンジではリセットしません。
このCC11値にパン位置の補正を適用し、中央から左右端へ離れるほど直線的に減衰させます。
さらに`--volume-gamma`（既定値`0.6`）でCC11値をガンマ補正します。MIDI CC7は127に固定します。
`<expression fixed="true" />`を指定したトラックではCC11を常に127に固定し、
このトラックの音量をノートオンベロシティへ移します。
CPS-2の符号付きピッチベンドはMIDIピッチホイールに変換します。また、
ポルタメントレートはタイでつながる音符間の連続的なピッチホイール変化として
出力します。ビブラートは通常MIDI CC1（モジュレーション）へ量子化し、
深さ0はオフ、深さ1～42は`32`、43～84は`65`、85～127は`127`として出力します。
`<modulation value="false">`で指定した音色はCC1を使わず、ROMの深度・速度テーブルから
三角波のピッチベンドを生成し、ポルタメントや符号付きピッチベンドと合成します。
`0x0C`のデチューンとタイのポルタメントは別々に上書きせず、半音オフセットとして加算して
1つのMIDIピッチホイールイベントへ出力します。

`unity_key`による移調は既定では無効です。`--unity-key-reference MIDI_NOTE`を
指定した場合、各楽器が参照するサンプルの基準音がそのMIDIノートになるよう、
`MIDI_NOTE - unity_key`半音だけ移調します。これは音域・調性を変える正規化であり、
ゲーム本来の絶対音程を復元する処理ではありません。音源や目的に合う根拠がない場合は、
オプションを付けずシーケンスのノート番号を使ってください。

ピッチ変化を使うトラックでは、MIDIピッチベンドの範囲を上下18半音に設定します。
ROM解析で確認したタイ音符間の最大音程差は1オクターブで、ピッチベンドと
ビブラートの同時適用に備えた余裕があります。MIDIのピッチベンドはチャンネル
単位で適用されます。

通常のノートゲート長は `delta * gate / 256`（`gate` は8ビット値）で、
次のデルタ時間までに終了するため、通常の音符は重なりません。タイはMIDIノートの
タイ属性ではなく、先頭ノートを発音したままポルタメントレートに応じてピッチホイール
で音程を移動します。タイ音符ごとのノートオン／ノートオフは発生させず、
生成したトラックでは各MIDIチャンネルで同時に発音するノートが最大1つです。
ゲート長が0の音符は、
同じティックでノートオンの直後にノートオフを出力します。

`0x16`（Loop Always）のトラックは、まず曲全体の長さを計測し、再生時に
終点まで繰り返し区間を再展開します。`time`属性がある場合は指定時間を終点にし、
ない場合は最長トラックの長さを使います。

LFOは62.5 Hzのドライバーフレームごとに更新されます。ROMの増分テーブルと
上限テーブルに基づく三角波は、深さの上限で折り返します。そのため、実際の周期は
連続値による近似式 `4 * 65536 / lfo_rate_units` とわずかに異なる場合があります。
例えば、レートインデックス90（`0x32B0`）の測定周期は22フレーム（2.84 Hz）、
インデックス120（`0xBCC4`）は6フレーム（10.42 Hz）です。深さインデックス30
（`0x2D` 単位。`0x100` が1半音）は、±0.175781半音（±17.58セント）です。
MIDI出力との差は14ビットのピッチホイール量子化の範囲内です。ROMで使われる
深さインデックスは最大100（±3.90625半音）です。MIDIイベントは、各シーケンスの
テンポに基づき、対応するドライバーフレームの時刻に配置されます。

この初期版では、ゲームごとのROM配置と曲情報をXMLで指定できますが、シーケンス
解析はCPS-2 V1.05の音楽ドライバーと既知のコマンドテーブルを対象としています。
MIDIには解析した音符・制御イベントを出力します。抽出したQSound WAVは個別の
サンプルファイルであり、MIDI音色として自動的に組み立てる処理やCPS-2の
楽器エンベロープ再現は行いません。そのため、MIDIの再生にはMIDIプレーヤー側の
音源が使われ、ゲーム本来のQSound音色とは異なります。
