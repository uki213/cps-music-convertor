import sys
import os
import argparse
import mido

def get_tick_from_sec(mid_file, target_sec):
    """テンポ変化を考慮して指定秒数に対応する絶対tickを求める"""
    tpb = mid_file.ticks_per_beat
    tempo = 500000  # デフォルト 120 BPM
    current_sec = 0.0
    current_tick = 0

    for msg in mido.merge_tracks(mid_file.tracks):
        delta_sec = mido.tick2second(msg.time, tpb, tempo)
        if current_sec + delta_sec >= target_sec:
            remain_sec = target_sec - current_sec
            return current_tick + int(mido.second2tick(remain_sec, tpb, tempo))
        current_sec += delta_sec
        current_tick += msg.time
        if msg.type == 'set_tempo':
            tempo = msg.tempo

    return current_tick

def master_fade_out_smf(input_path, output_path, fade_sec=5.0, steps=24, curve="exp"):
    mid = mido.MidiFile(input_path)
    total_sec = mid.length

    if total_sec <= 0:
        print(f"  [スキップ] 再生時間が0秒です: {input_path}")
        return False

    fade_start_sec = max(0.0, total_sec - fade_sec)
    fade_events = []
    last_vol = None

    for i in range(steps + 1):
        ratio = i / steps
        if curve == "exp":
            vol = int(round(127 * ((1.0 - ratio) ** 2)))
        else:
            vol = int(round(127 * (1.0 - ratio)))

        if vol == last_vol:
            continue
        last_vol = vol

        t_sec = fade_start_sec + (fade_sec * ratio)
        t_tick = get_tick_from_sec(mid, t_sec)
        # GM Master Volume: F0 7F 7F 04 01 00 [MSB] F7
        msg = mido.Message('sysex', data=[0x7F, 0x7F, 0x04, 0x01, 0x00, vol])
        fade_events.append((t_tick, msg))

    # トラック0にマージ
    target_track = mid.tracks[0]
    existing_events = []
    abs_tick = 0
    for msg in target_track:
        abs_tick += msg.time
        if msg.type != 'end_of_track':
            existing_events.append((abs_tick, msg))

    merged = existing_events + fade_events
    merged.sort(key=lambda x: x[0])

    new_track = mido.MidiTrack()
    prev_tick = 0
    for tick, msg in merged:
        new_track.append(msg.copy(time=tick - prev_tick))
        prev_tick = tick

    new_track.append(mido.MetaMessage('end_of_track', time=0))
    mid.tracks[0] = new_track
    mid.save(output_path)

    print(f"  [完了] {os.path.basename(output_path)} (総時間: {total_sec:.2f}秒 / 挿入: {len(fade_events)}イベント)")
    return True

def main():
    parser = argparse.ArgumentParser(description="SMFファイルの末尾をGM Master Volumeで一括フェードアウトします。")
    parser.add_argument("files", nargs="+", help="処理するSMFファイル（複数指定・D&D可）")
    parser.add_argument("-s", "--sec", type=float, default=5.0, help="フェードアウト秒数 (デフォルト: 5.0)")
    parser.add_argument("-n", "--steps", type=int, default=24, help="段階数 (デフォルト: 24)")
    parser.add_argument("-c", "--curve", choices=["linear", "exp"], default="exp", help="カーブ形状 (デフォルト: exp)")
    parser.add_argument("-o", "--suffix", default="_fade", help="出力ファイル名の接尾辞 (デフォルト: _fade)")
    args = parser.parse_args()

    success_count = 0
    for file_path in args.files:
        if not os.path.isfile(file_path):
            print(f"[エラー] ファイルが見つかりません: {file_path}")
            continue

        base, ext = os.path.splitext(file_path)
        if ext.lower() not in (".mid", ".midi", ".smf"):
            print(f"[スキップ] 非対応の拡張子です: {file_path}")
            continue

        output_path = f"{base}{args.suffix}{ext}"
        try:
            if master_fade_out_smf(file_path, output_path, args.sec, args.steps, args.curve):
                success_count += 1
        except Exception as e:
            print(f"  [エラー] {os.path.basename(file_path)}: {e}")

    print(f"\n処理終了: {success_count} / {len(args.files)} ファイルを変換しました。")

if __name__ == "__main__":
    main()
    # ドラッグ＆ドロップで開いた際に結果を確認できるよう一時停止
    if len(sys.argv) > 1 and os.name == 'nt':
        input("\nEnterキーを押して終了します...")