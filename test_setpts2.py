import subprocess, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
src = tmp / 'input.mp4'

# Create a 2-second test video
subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'testsrc=duration=2:size=320x180:rate=25',
                '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(src)],
               capture_output=True)

# Test: linear speed expression PTS/(1+0.5*t) - no commas!
r = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                    'setpts=PTS/(1+0.5*t)', '-an', str(tmp / 'out.mp4')],
                   capture_output=True, text=True)
print('setpts=PTS/(1+0.5*t):', 'PASS' if r.returncode == 0 else 'FAIL')
if r.returncode != 0:
    print('  stderr:', r.stderr[-300:])

# Test: PTS/(v0+(v1-v0)*(t-t0)/(t1-t0)) - linear ramp expression
r2 = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                     'setpts=PTS/(1+(2-1)*(t-0)/(2-0))', '-an', str(tmp / 'out2.mp4')],
                    capture_output=True, text=True)
print('setpts=PTS/(1+(2-1)*(t-0)/(2-0)):', 'PASS' if r2.returncode == 0 else 'FAIL')
if r2.returncode != 0:
    print('  stderr:', r2.stderr[-300:])
