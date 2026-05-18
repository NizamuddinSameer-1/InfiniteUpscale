import subprocess
import os
import math
import shutil
import hashlib
import json
import time
from collections import namedtuple

# Added Logging Setup
from logger_setup import get_logger, Timer
logger = get_logger(__name__)

Segment = namedtuple('Segment', ['index', 'filepath'])


def _wait_for_file(filepath, timeout=30):
    """
    Wait for a file to actually exist on disk.
    OneDrive on Windows can delay file availability.
    """
    abs_path = os.path.abspath(filepath)
    start = time.time()
    while time.time() - start < timeout:
        if os.path.exists(abs_path) and os.path.getsize(abs_path) > 0:
            try:
                with open(abs_path, 'rb') as f:
                    f.read(4)
                return True
            except (PermissionError, OSError):
                pass
        time.sleep(1)
    return False


def get_duration(video_path):
    """Get video duration in seconds."""
    abs_path = os.path.abspath(video_path)

    if not _wait_for_file(abs_path, timeout=30):
        print(f"❌ File not found after 30s: {abs_path}")
        return 0

    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        abs_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        return float(result.stdout.strip())
    except ValueError:
        print(f"⚠️ Could not get duration for {abs_path}")
        print(f"   stdout: {result.stdout}")
        print(f"   stderr: {result.stderr}")
        return 0


def get_video_info(video_path):
    """Get detailed video info: duration, resolution, fps, codec."""
    abs_path = os.path.abspath(video_path)
    cmd = [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,codec_name,nb_frames",
        "-show_entries", "format=duration",
        "-of", "json",
        abs_path
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        data = json.loads(result.stdout)
        stream = data.get("streams", [{}])[0]
        fmt = data.get("format", {})

        fps_str = stream.get("r_frame_rate", "30/1")
        if "/" in fps_str:
            num, den = fps_str.split("/")
            fps = float(num) / float(den) if float(den) > 0 else 30
        else:
            fps = float(fps_str)

        return {
            "width": stream.get("width", 0),
            "height": stream.get("height", 0),
            "fps": round(fps, 2),
            "codec": stream.get("codec_name", "unknown"),
            "duration": float(fmt.get("duration", 0)),
            "nb_frames": stream.get("nb_frames", "N/A"),
        }
    except Exception as e:
        print(f"⚠️ Could not parse video info: {e}")
        return {"duration": get_duration(video_path)}


def get_file_hash(filepath):
    """Get MD5 hash of a file for comparison."""
    h = hashlib.md5()
    with open(filepath, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()


def clean_all_temp(base_dir="temp"):
    """Nuclear clean — remove EVERYTHING in temp/"""
    if os.path.exists(base_dir):
        print(f"🧹 Nuclear clean: removing all of {base_dir}/")
        shutil.rmtree(base_dir)
    os.makedirs(base_dir, exist_ok=True)


def split_video(input_path, num_segments, output_dir):
    """
    Split video into segments.
    
    CRITICAL FIX: Re-encode instead of -c copy
    
    OLD: -c copy → cuts at nearest keyframe → segments have wrong duration
    NEW: re-encode → cuts at EXACT timestamp → clean segment boundaries
    """
    logger.info(
        f"[VIDEO] Splitting | input={input_path} | "
        f"segments={num_segments} | output_dir={output_dir}"
    )
    try:
        with Timer("split_video", logger):
            abs_input = os.path.abspath(input_path)

            if os.path.exists(output_dir):
                shutil.rmtree(output_dir)
            os.makedirs(output_dir, exist_ok=True)

            duration = get_duration(abs_input)
            if duration <= 0:
                print(f"❌ Could not determine video duration!")
                raise ValueError("Could not determine video duration!")

            seg_len = duration / num_segments

            print(f"\n📐 Splitting {duration:.2f}s video into {num_segments} segments of ~{seg_len:.2f}s each")

            info = get_video_info(abs_input)
            print(f"   Input: {info.get('width')}x{info.get('height')} @ {info.get('fps')}fps, codec={info.get('codec')}")

            segments = []
            total_seg_duration = 0

            for i in range(num_segments):
                start_time = i * seg_len
                is_last = (i == num_segments - 1)

                out_path = os.path.join(output_dir, f"part_{i:02d}.mp4")
                abs_out = os.path.abspath(out_path)

                cmd = [
                    "ffmpeg", "-y",
                    "-ss", f"{start_time:.3f}",
                    "-i", abs_input,
                ]

                if not is_last:
                    cmd += ["-t", f"{seg_len:.3f}"]

                cmd += [
                    "-c:v", "libx264",
                    "-preset", "fast",
                    "-crf", "18",
                    "-c:a", "aac",
                    "-b:a", "128k",
                    "-movflags", "+faststart",
                    "-avoid_negative_ts", "make_zero",
                    "-fflags", "+genpts",
                    abs_out
                ]

                run_result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

                if run_result.returncode != 0:
                    print(f"  ❌ Segment {i} encoding failed!")
                    print(f"     stderr: {run_result.stderr[-300:]}")
                    continue

                if not os.path.exists(abs_out) or os.path.getsize(abs_out) < 1000:
                    print(f"  ❌ Segment {i} failed to create or is too small!")
                    continue

                seg_size = os.path.getsize(abs_out) / (1024 * 1024)
                seg_duration = get_duration(abs_out)
                total_seg_duration += seg_duration

                segments.append(Segment(i, out_path))
                print(f"  ✅ Segment {i}: {out_path} ({seg_size:.1f}MB, {seg_duration:.2f}s)")

            print(f"📊 Split into {len(segments)} segments "
                  f"(total: {total_seg_duration:.2f}s from {duration:.2f}s input)")

            if abs(total_seg_duration - duration) > 0.5:
                print(f"  ⚠️ WARNING: Segment total ({total_seg_duration:.2f}s) differs from "
                      f"input ({duration:.2f}s) by {abs(total_seg_duration - duration):.2f}s!")

            result = segments

        logger.info(f"[VIDEO] Split complete | got={len(result)} segments")
        return result

    except Exception as e:
        logger.exception(f"[VIDEO] Split FAILED | error={e}")
        raise


def merge_videos(input_files, output_path):
    """
    Merge processed segments back together.

    CRITICAL FIX: Re-encode during merge instead of -c copy
    """
    logger.info(
        f"[VIDEO] Merging {len(input_files)} files | "
        f"output={output_path} | "
        f"inputs={input_files}"
    )
    try:
        with Timer("merge_videos", logger):
            abs_output = os.path.abspath(output_path)

            print(f"\n{'='*60}")
            print(f"🔗 MERGING {len(input_files)} segments → {output_path}")
            print(f"{'='*60}")

            valid_paths = []
            file_hashes = {}
            total_input_duration = 0

            for i, p in enumerate(input_files):
                abs_p = os.path.abspath(p)

                if not os.path.exists(abs_p):
                    print(f"  ❌ MISSING: {abs_p}")
                    continue

                size = os.path.getsize(abs_p)
                size_mb = size / (1024 * 1024)

                if size < 10000:
                    print(f"  ❌ TOO SMALL ({size} bytes): {abs_p}")
                    continue

                file_hash = get_file_hash(abs_p)
                seg_info = get_video_info(abs_p)
                seg_duration = seg_info.get("duration", 0)
                total_input_duration += seg_duration

                print(f"  [{i}] ✅ {os.path.basename(abs_p)} "
                      f"({size_mb:.1f}MB, {seg_duration:.2f}s, "
                      f"{seg_info.get('width')}x{seg_info.get('height')} "
                      f"@{seg_info.get('fps')}fps, "
                      f"hash={file_hash[:8]}...)")

                if file_hash in file_hashes:
                    other_idx = file_hashes[file_hash]
                    print(f"  ⚠️ WARNING: Segment {i} is IDENTICAL to segment {other_idx}!")

                file_hashes[file_hash] = i
                valid_paths.append(abs_p)

            if len(valid_paths) == 0:
                print(f"  ❌ No valid segments to merge!")
                raise ValueError("No valid segments to merge!")

            if len(valid_paths) != len(input_files):
                print(f"  ⚠️ Only {len(valid_paths)}/{len(input_files)} segments valid!")

            print(f"\n  📊 Total input segment duration: {total_input_duration:.2f}s")

            merge_dir = os.path.dirname(abs_output)
            os.makedirs(merge_dir, exist_ok=True)
            list_file = os.path.join(merge_dir, "merge_list.txt")

            with open(list_file, "w") as f:
                for p in valid_paths:
                    safe_path = p.replace("\\", "/")
                    f.write(f"file '{safe_path}'\n")

            if os.path.exists(abs_output):
                os.remove(abs_output)

            first_info = get_video_info(valid_paths[0])
            target_fps = first_info.get("fps", 30)
            target_w = first_info.get("width", 1920)
            target_h = first_info.get("height", 1080)

            print(f"  🎯 Target: {target_w}x{target_h} @ {target_fps}fps")

            cmd = [
                "ffmpeg", "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", list_file,
                "-c:v", "libx264",
                "-preset", "medium",
                "-crf", "18",
                "-r", str(target_fps),
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                "-avoid_negative_ts", "make_zero",
                "-fflags", "+genpts",
                abs_output
            ]

            print(f"\n  🔧 Running merge (re-encoding)...")
            run_result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

            if run_result.returncode != 0:
                print(f"  ❌ FFmpeg merge with re-encode failed!")
                print(f"  stderr: {run_result.stderr[-500:]}")

                print(f"  🔄 Trying fallback with -c copy...")
                cmd_copy = [
                    "ffmpeg", "-y",
                    "-f", "concat", "-safe", "0",
                    "-i", list_file,
                    "-c", "copy",
                    abs_output
                ]
                result2 = subprocess.run(cmd_copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                if result2.returncode != 0:
                    print(f"  ❌ Fallback also failed!")
                    print(f"  stderr: {result2.stderr[-300:]}")
                    raise RuntimeError("FFmpeg fallback merge failed!")

            if os.path.exists(abs_output):
                out_size = os.path.getsize(abs_output) / (1024 * 1024)
                out_duration = get_duration(abs_output)
                out_info = get_video_info(abs_output)

                print(f"\n  ✅ Merged: {output_path}")
                print(f"     Size: {out_size:.1f}MB")
                print(f"     Duration: {out_duration:.2f}s")
                print(f"     Resolution: {out_info.get('width')}x{out_info.get('height')}")
                print(f"     FPS: {out_info.get('fps')}")

                duration_diff = abs(out_duration - total_input_duration)
                if duration_diff > 1.0:
                    print(f"\n  ⚠️ DURATION MISMATCH!")
                    print(f"     Input segments total: {total_input_duration:.2f}s")
                    print(f"     Output:               {out_duration:.2f}s")
                    print(f"     Missing:              {total_input_duration - out_duration:.2f}s")

                    if out_duration < total_input_duration * 0.8:
                        print(f"  ❌ Output is less than 80% of input duration!")
                else:
                    print(f"  ✅ Duration check passed (diff: {duration_diff:.2f}s)")
            else:
                print(f"  ❌ Output file not created!")
                raise RuntimeError("Output file not created!")

        # After successful timer logic
        size_mb = os.path.getsize(output_path) / 1024 / 1024
        logger.info(
            f"[VIDEO] Merge complete | "
            f"output={output_path} | size={size_mb:.2f}MB"
        )
        return output_path

    except Exception as e:
        logger.exception(f"[VIDEO] Merge FAILED | error={e}")
        raise


def normalize_segment(input_path, output_path, target_fps=30, target_width=None, target_height=None):
    """Re-encode a single segment to ensure consistent parameters."""
    abs_in = os.path.abspath(input_path)
    abs_out = os.path.abspath(output_path)

    cmd = [
        "ffmpeg", "-y",
        "-i", abs_in,
        "-c:v", "libx264",
        "-preset", "fast",
        "-crf", "18",
        "-r", str(target_fps),
    ]

    if target_width and target_height:
        cmd += ["-vf", f"scale={target_width}:{target_height}:force_original_aspect_ratio=decrease,pad={target_width}:{target_height}:(ow-iw)/2:(oh-ih)/2"]

    cmd += [
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-avoid_negative_ts", "make_zero",
        abs_out
    ]

    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    return result.returncode == 0


def normalize_and_merge(paths, output_path, target_fps=30):
    """Normalize ALL segments to identical parameters, then merge."""
    print(f"\n🔧 Normalizing {len(paths)} segments before merge...")

    merge_dir = os.path.dirname(os.path.abspath(output_path))
    norm_dir = os.path.join(merge_dir, "normalized")
    os.makedirs(norm_dir, exist_ok=True)

    first_info = get_video_info(paths[0])
    target_w = first_info.get("width", 1920)
    target_h = first_info.get("height", 1080)

    normalized_paths = []
    for i, p in enumerate(paths):
        norm_path = os.path.join(norm_dir, f"norm_{i:02d}.mp4")
        print(f"  Normalizing segment {i}...")
        success = normalize_segment(
            p, norm_path,
            target_fps=target_fps,
            target_width=target_w,
            target_height=target_h
        )
        if success and os.path.exists(norm_path):
            dur = get_duration(norm_path)
            size = os.path.getsize(norm_path) / (1024*1024)
            print(f"  ✅ Normalized: {dur:.2f}s, {size:.1f}MB")
            normalized_paths.append(norm_path)
        else:
            print(f"  ❌ Normalization failed for segment {i}")
            normalized_paths.append(os.path.abspath(p))

    result = merge_videos(normalized_paths, output_path)

    shutil.rmtree(norm_dir, ignore_errors=True)

    return result