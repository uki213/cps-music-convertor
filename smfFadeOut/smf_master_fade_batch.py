def get_initial_master_volume(mid_file, target_tick, default_vol=127):
    """指定tickより前に設定されている最新のGM Master Volume (MSB) を取得する"""
    current_vol = default_vol
    abs_tick = 0

    # 全トラックを時間順にマージして検索
    for msg in mido.merge_tracks(mid_file.tracks):
        abs_tick += msg.time
        if abs_tick > target_tick:
            break
        # GM Master Volume: F0 7F 7F 04 01 [LSB] [MSB] F7
        # midoのmsg.dataは先頭のF0と末尾のF7を除いたタプル
        if msg.type == 'sysex' and len(msg.data) >= 6:
            d = msg.data
            if d[0] == 0x7F and d[1] == 0x7F and d[2] == 0x04 and d[3] == 0x01:
                current_vol = d[5]  # MSBを取得

    return current_vol

def master_fade_out_smf(input_path, output_path, fade_sec=5.0, steps=24, curve="exp"):
    mid = mido.MidiFile(input_path)
    total_sec = mid.length

    if total_sec <= 0:
        print(f"  [スキップ] 再生時間が0秒です: {input_path}")
        return False

    fade_start_sec = max(0.0, total_sec - fade_sec)
    fade_start_tick = get_tick_from_sec(mid, fade_start_sec)

    # ★ フェード開始直前のマスターボリュームを取得（未設定なら127）
    start_vol = get_initial_master_volume(mid, fade_start_tick, default_vol=127)

    fade_events = []
    last_vol = None

    for i in range(steps + 1):
        ratio = i / steps
        if curve == "exp":
            vol = int(round(start_vol * ((1.0 - ratio) ** 2)))
        else:
            vol = int(round(start_vol * (1.0 - ratio)))

        if vol == last_vol:
            continue
        last_vol = vol

        t_sec = fade_start_sec + (fade_sec * ratio)
        t_tick = get_tick_from_sec(mid, t_sec)
        msg = mido.Message('sysex', data=[0x7F, 0x7F, 0x04, 0x01, 0x00, vol])
        fade_events.append((t_tick, msg))

    # トラック0にマージ（既存処理と同じ）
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

    print(f"  [完了] {os.path.basename(output_path)} (開始音量: {start_vol} → 0 / 総時間: {total_sec:.2f}秒 / 挿入: {len(fade_events)}イベント)")
    return True