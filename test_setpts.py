import subprocess, tempfile
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
src = tmp / 'input.mp4'

# Create a 2-second test video
subprocess.run(['ffmpeg', '-y', '-f', 'lavfi', '-i', 'testsrc=duration=2:size=320x180:rate=25',
                '-f', 'lavfi', '-i', 'sine=frequency=440:duration=2',
                '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(src)],
               capture_output=True)

# Test 1: constant speed division
r1 = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf', 'setpts=PTS/2', '-an',
                     str(tmp / 'out1.mp4')], capture_output=True, text=True)
print('Test 1 (setpts=PTS/2):', 'PASS' if r1.returncode == 0 else 'FAIL')
if r1.returncode != 0:
    print('  stderr:', r1.stderr[-300:])

# Test 2: if() expression with raw commas
r2 = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                     'setpts=PTS/if(lt(t,1),1,2)', '-an', str(tmp / 'out2.mp4')],
                    capture_output=True, text=True)
print('Test 2 (setpts=PTS/if(lt(t,1),1,2)):', 'PASS' if r2.returncode == 0 else 'FAIL')
if r2.returncode != 0:
    print('  stderr:', r2.stderr[-300:])

# Test 3: escaped commas
r3 = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                     'setpts=PTS/if(lt(t\\,1)\\,1\\,2)', '-an', str(tmp / 'out3.mp4')],
                    capture_output=True, text=True)
print('Test 3 (setpts with escaped commas):', 'PASS' if r3.returncode == 0 else 'FAIL')
if r3.returncode != 0:
    print('  stderr:', r3.stderr[-300:])

# Test 4: (PTS-STARTPTS)/2 format (existing working pattern)
r4 = subprocess.run(['ffmpeg', '-y', '-i', str(src), '-vf',
                     'setpts=(PTS-STARTPTS)/2', '-an', str(tmp / 'out4.mp4')],
                    capture_output=True, text=True)
print('Test 4 (setpts=(PTS-STARTPTS)/2):', 'PASS' if r4.returncode == 0 else 'FAIL')
if r4.returncode != 0:
    print('  stderr:', r4.stderr[-300:])
