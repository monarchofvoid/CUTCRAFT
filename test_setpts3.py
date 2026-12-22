import subprocess, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
src = tmp / 'input.mp4'

subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'testsrc=duration=2:size=320x180:rate=25',
                '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(src)],
               capture_output=True)

# Test: PTS/(1+0.5*T) - uppercase T
r = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                    'setpts=PTS/(1+0.5*T)', '-an', str(tmp / 'out.mp4')],
                   capture_output=True, text=True)
print('setpts=PTS/(1+0.5*T):', 'PASS' if r.returncode == 0 else 'FAIL')
if r.returncode != 0:
    print('  stderr:', r.stderr[-300:])

# Test: linear ramp expression with T
r2 = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                     'setpts=PTS/(1+(2-1)*(T-0)/(2-0))', '-an', str(tmp / 'out2.mp4')],
                    capture_output=True, text=True)
print('setpts=PTS/(1+(2-1)*(T-0)/(2-0)):', 'PASS' if r2.returncode == 0 else 'FAIL')
if r2.returncode != 0:
    print('  stderr:', r2.stderr[-300:])
