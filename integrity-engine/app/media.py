from __future__ import annotations
import subprocess

def build_compose_command(candidate_video:str, interviewer_video:str, output:str, subtitles:str|None=None)->list[str]:
    filt='[0:v]scale=640:720[left];[1:v]scale=640:720[right];[left][right]hstack=inputs=2[v]'
    cmd=['ffmpeg','-y','-i',candidate_video,'-i',interviewer_video,'-filter_complex',filt,'-map','[v]','-map','0:a?','-c:v','libx264','-preset','medium','-crf','21','-c:a','aac']
    if subtitles: cmd += ['-vf',f'subtitles={subtitles}']
    return cmd+[output]

def compose(candidate_video:str,interviewer_video:str,output:str,subtitles:str|None=None)->dict:
    cmd=build_compose_command(candidate_video,interviewer_video,output,subtitles)
    proc=subprocess.run(cmd,capture_output=True,text=True)
    return {'ok':proc.returncode==0,'command':cmd,'stderr':proc.stderr[-4000:]}
