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

CC11（Expression）に固定の加算値を設定する場合は、`--expression-offset`
またはエイリアスの`--cc11-offset`を指定します。値は符号付きのMIDI値で、
最終的なCC11値は0～127へクランプします。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --expression-offset 10
```

CC11を相対的に増やすには`--cc11-boost-percent`を指定します。例えば`20`なら
Expression合成値を1.2倍し、その後に`--cc11-offset`の加算値を適用します。
結果は0～127へクランプされます。既定値は`0`（変更なし）です。

```powershell
python .\cps2\convert_to_midi.py .\cps2\games\ssf2t.xml --cc11-boost-percent 20
```

プログラムチェンジのBank LSBに加算する場合は、`--bank-lsb-offset`
を指定します。既定値は`2`で、`bank + offset`を0～127へクランプします。
Bank MSBは124のままです。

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
[xmcota.xml](./games/xmcota.xml) はXMLの記述例です。

## 変換内容と制限

MIDIの分解能は48 PPQN、ノートオンのベロシティは127です。テンポ、プログラム
チェンジ、トラック音量、Expression、パンは、MIDIで表現できる範囲で出力します。
GM Master Volumeは各MIDIファイルの先頭で127（最大）に設定します。
`0x1A`はVGMTransでも音量イベントとして出力されていないため無視します。
トラック音量（`0x07`）とトレモロ深度（`0x1C`）はCC11へ出力します。
トラック音量とトレモロは
`trackVolume * expression / 127`として合成し、プログラムチェンジではリセットしません。
CPS-2の符号付きピッチベンドはMIDIピッチホイールに変換します。また、
ポルタメントレートはタイでつながる音符間の連続的なピッチホイール変化として
出力します。ビブラートの深さはMIDI CC1（モジュレーション）へ量子化し、
深さ0はオフ、深さ1～42は`32`、43～84は`65`、85～127は`127`として出力します。
ビブラートの開始時と深さ変更時に対応するCC1値を送り、深さ0またはビブラート終了時には
`0`を送ります。
ビブラートの周期はMIDI音源側のモジュレーション周期に任せます。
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
