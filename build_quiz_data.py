#!/usr/bin/env python3
"""Generate browser-ready quiz data from the exam-prep notebooks."""
from __future__ import annotations
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(__file__).with_name('quiz-data.json')
COURSES = [
    ('LLM', 'LLM_시험내용정리_빈칸정답삽입.ipynb', 'llm'),
    ('Vision', 'Vision_문제집_코드빈칸.ipynb', 'vision'),
    ('Data', 'Data_문제집_코드빈칸.ipynb', 'data'),
    ('RAG', 'RAG_문제집_코드빈칸.ipynb', 'rag'),
    ('On-device', 'on_device.ipynb', 'ondevice'),
]

def source(cell):
    return ''.join(cell.get('source', []))

def plain(text):
    text = re.sub(r'`([^`]*)`', r'\1', text)
    text = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
    return text.strip()

def question_title(cells, code_i, fallback):
    for j in range(code_i - 1, -1, -1):
        if cells[j]['cell_type'] != 'markdown':
            continue
        text = source(cells[j]).strip()
        m = re.search(r'^#{2,4}\s*(?:문제\s*\d+[.:]?\s*)?(.+)$', text, re.M)
        if m and ('문제' in text or re.search(r'^#{2,3}\s+[^#]+', text)):
            title = plain(m.group(1)).splitlines()[0].strip()
            if title and not title.lower().startswith(('정답', '간략 해설')):
                return title[:140]
        if re.search(r'정답|해설', text[:120]):
            break
    return fallback

def hints(code, prompt=''):
    lines = []
    for line in code.splitlines():
        m = re.match(r'\s*#\s*(?:힌트|hint)\s*[:：]?\s*(.*)', line, re.I)
        if m and m.group(1).strip(): lines.append(m.group(1).strip())
    if not lines:
        for line in prompt.splitlines():
            m = re.match(r'\s*(?:[-*]\s*)?(?:\*\*)?(?:힌트|hint)(?:\*\*)?\s*[:：]?\s*(.*)', line, re.I)
            if m and m.group(1).strip(): lines.append(plain(m.group(1)))
    return '\n'.join(lines)

def answers_from_backticks(text):
    # Notebook answer keys consistently put each answer in inline code.
    return [x.strip() for x in re.findall(r'`([^`]+)`', text) if x.strip()]

def hint_line_leaks(line, answers):
    visible = re.sub(r'`([^`]*)`', r'\1', line).casefold()
    compact = re.sub(r'\s+', '', visible)
    for answer in answers:
        answer = answer.strip().casefold()
        if not answer:
            continue
        if re.fullmatch(r'[a-z0-9_]+', answer) and len(answer) <= 4:
            if re.search(rf'(?<![a-z0-9_]){re.escape(answer)}(?![a-z0-9_])', visible):
                return True
        elif re.sub(r'\s+', '', answer) in compact:
            return True
    return False

def safe_hint(raw_hint, answers):
    # Drop any source hint line that contains an answer verbatim. Keep only
    # conceptual clues, and use a neutral study prompt if every line leaks.
    safe_lines = [line for line in raw_hint.splitlines() if line.strip() and not hint_line_leaks(line, answers)]
    if safe_lines:
        return '\n'.join(safe_lines)
    return '코드의 입력과 출력 형태, 주변 단계의 역할을 살펴보세요. 필요한 연산이 무엇인지 먼저 정리한 뒤 빈칸을 채워 보세요.'

def concept_summary(question):
    answers=question['answers']; candidates=[]
    aliases={
        'dataset':'데이터셋', 'vocab_size':'단어장 크기', 'output_dim':'벡터 차원', 'input_ids':'토큰 ID 입력',
        'linear':'선형 변환층', 'softmax':'확률 정규화 함수', 'cross_entropy':'분류 손실 함수', 'argmax':'최댓값 선택',
        'train':'학습 모드', 'eval':'평가 모드', 'zero_grad':'기울기 초기화', 'backward':'역전파', 'step':'파라미터 갱신',
        'parameters':'모델 파라미터', 'lr':'학습률', 'rank':'저랭크 차원', 'alpha':'조절 계수',
        'false':'비활성화 설정', 'true':'활성화 설정', 'num_classes':'분류 클래스 수', 'pad_token_id':'패딩 토큰 ID',
        'mean':'평균', 'var':'분산', 'scale':'스케일 값', 'shift':'이동 값', 'log_probs':'로그 확률',
    }
    answer_labels=set()
    for answer in answers:
        answer=plain(answer).strip()
        answer_labels.add(answer.casefold())
        if '=' in answer: answer_labels.add(answer.split('=',1)[0].strip().casefold())
        if ':' in answer: answer_labels.add(answer.split(':',1)[0].strip().casefold())
    for raw in question.get('explanation','').splitlines():
        line=re.sub(r'^\s*\d+[.)]\s*','',plain(raw)).strip()
        if ':' in line:
            label,rest=line.split(':',1)
            if label.strip().casefold() in answer_labels or hint_line_leaks(label,answers): line=rest.strip()
        if not line or re.search(r'해당 빈칸|문제 셀에서 비워진 핵심 구현|정답을 확인하고',line,re.I): continue
        candidates.extend(x.strip() for x in re.split(r'(?<=[.!?])\s+|(?<=다\.)\s*',line) if x.strip())
    prompt=question.get('prompt','')
    for raw in prompt.splitlines():
        line=plain(raw).strip().lstrip('-•* ').strip()
        line=re.sub(r'^(?:목적|개요|설명|핵심 개념)\s*[:：]\s*','',line)
        if not line or line.startswith('#') or re.search(r'원본 파일|code cell|출제 포인트|관찰 포인트|빈칸을 채워|아래 코드를|다음 코드를|완성하세요',line,re.I): continue
        candidates.extend(x.strip() for x in re.split(r'(?<=[.!?])\s+|(?<=다\.)\s*',line) if x.strip())
    safe=[]; seen=set()
    for sentence in candidates:
        sentence=re.sub(r'\s+',' ',sentence).strip()
        for answer in sorted(answers,key=len,reverse=True):
            alias=aliases.get(answer.strip().casefold())
            if alias:
                sentence=re.sub(rf'(?<![A-Za-z0-9_]){re.escape(answer.strip())}(?![A-Za-z0-9_])',alias,sentence,flags=re.I)
        if len(sentence)<22 or hint_line_leaks(sentence,answers): continue
        key=sentence.casefold()
        if key in seen: continue
        seen.add(key);safe.append(sentence)
        if len(safe)==2: break
    if safe: return ' '.join(safe)
    title=plain(question.get('title','이 문제')).strip()
    if hint_line_leaks(title,answers):
        return '이 문항은 추가 학습 파라미터를 효율적으로 사용하는 기법의 구성과 데이터 흐름을 이해하는 문제입니다.'
    return f'{title}에 관련된 코드 단계의 목적과 데이터 흐름을 이해하는 문항입니다.'

def hide_answer_comments(code, answers):
    # Keep executable code intact but omit comment text that quotes an answer.
    kept = []
    for line in code.splitlines():
        if '#' in line:
            code_part, comment = line.split('#', 1)
            if hint_line_leaks(comment, answers):
                if not code_part.strip():
                    continue
                line = code_part.rstrip()
        kept.append(line)
    return '\n'.join(kept)

def slotize_explicit(code, answers):
    """Turn notebook blank tokens into inline answer slots."""
    lines=code.splitlines(); index=0; pattern=re.compile(r'\?{3,}|_{4,}')
    out=[]
    for line in lines:
        if line.lstrip().startswith('#'):
            out.append(line); continue
        def replace(_):
            nonlocal index
            token=f'%%BLANK_{index}%%'; index+=1; return token
        out.append(pattern.sub(replace,line))
    return '\n'.join(out), answers

def split_compound_answers(code, answers):
    """Split a grouped key when its comma-separated parts fill distinct blanks."""
    blank_count=sum(len(re.findall(r'\?{3,}|_{4,}',line)) for line in code.splitlines() if not line.lstrip().startswith('#'))
    if blank_count==len(answers): return answers
    expanded=[]
    for answer in answers:
        if re.fullmatch(r'\s*[A-Za-z_]\w*(?:\s*,\s*[A-Za-z_]\w*)+\s*',answer): expanded.extend(x.strip() for x in answer.split(','))
        else: expanded.append(answer)
    return expanded if len(expanded)==blank_count else answers

def slotize_ondevice(code, answers):
    """Replace omitted code expressions/statements with inline slot markers."""
    lines=code.splitlines(); expected=[]; cursor=0
    for answer in answers:
        marker=f'%%BLANK_{len(expected)}%%'; placed=False
        for i in range(cursor,len(lines)):
            line=lines[i]
            if line.lstrip().startswith('#'): continue
            stripped=line.strip()
            # A blank right-hand side, including missing dictionary values.
            assign=re.match(r'^(\s*.+?=\s*)$',line)
            if assign and not re.search(r'==|!=|<=|>=',assign.group(1)[-3:]):
                lhs=assign.group(1).strip()[:-1].strip()
                if answer.startswith(lhs+'='):
                    value=answer[len(lhs)+1:].strip()
                    lines[i]=line+marker; expected.append(value);cursor=i+1;placed=True;break
            dictionary=re.match(r'^(\s*([\'\"][^\'\"]+[\'\"]\s*:)\s*)(,\s*)$',line)
            if dictionary and answer.startswith(dictionary.group(2)):
                value=answer[len(dictionary.group(2)):].strip().rstrip(',').strip()
                lines[i]=dictionary.group(1)+marker+dictionary.group(3);expected.append(value);cursor=i+1;placed=True;break
            # Some worksheets leave the operation itself after a visible prefix.
            if stripped and len(stripped)<len(answer) and answer.startswith(stripped):
                suffix=answer[len(stripped):].strip()
                if suffix:
                    lines[i]=line+marker;expected.append(suffix);cursor=i+1;placed=True;break
        # Use an empty line only when no partial assignment or expression matched.
        if not placed:
            for i in range(cursor,len(lines)):
                if not lines[i].strip():
                    lines[i]=lines[i]+marker;expected.append(answer.strip());cursor=i+1;placed=True;break
        if not placed:
            return code, answers, False
    return '\n'.join(lines), expected, True

def explanation(text):
    m = re.search(r'(?:간략\s*해설|해설)\s*\n?\n?(.*)', text, re.S | re.I)
    if m: return plain(m.group(1))
    # For numbered answer cards, preserve each per-answer explanation.
    bits = re.findall(r'해설\s*[:：]\s*(.*?)(?=\n\s*\d+\.\s*`|\Z)', text, re.S)
    return '\n'.join(plain(x) for x in bits if x.strip()) or '정답을 확인하고 관련 개념을 복습하세요.'

def answer_sections(text):
    # Return individual answer plus explanation from numbered markdown keys.
    sections = re.split(r'(?m)^\s*\d+\.\s*', text)
    result = []
    for section in sections[1:]:
        m = re.match(r'\s*`([^`]+)`', section)
        if not m: continue
        a = m.group(1).strip()
        e = re.search(r'해설\s*[:：]\s*(.*)', section, re.S)
        result.append((a, plain(e.group(1)) if e else ''))
    return result

def get_prompt(cells, code_i, start_after=-1):
    # Begin after the preceding answer card so it cannot leak into the next prompt.
    for j in range(code_i - 1, start_after, -1):
        if cells[j]['cell_type']=='markdown' and re.search(r'정답|채워야 할 답', source(cells[j])[:160]):
            start_after = j
            break
    parts=[]
    for j in range(max(start_after+1, 0), code_i):
        if cells[j]['cell_type']=='markdown':
            t=source(cells[j]).strip()
            if t and not re.search(r'^#{1,4}\s*(?:정답|간략 해설)', t): parts.append(plain(t))
    # Only the closest relevant prompt blocks, avoid carrying course intro text.
    return '\n\n'.join(parts[-2:])

def build_llm():
    cells=json.loads((ROOT/COURSES[0][1]).read_text())['cells']; out=[]; n=0
    for ai,c in enumerate(cells):
        if c['cell_type']!='markdown' or '채워야 할 핵심 답:' not in source(c): continue
        answer_text=source(c); m=re.search(r'채워야 할 핵심 답:\s*(.*?)(?=\n\s*#{1,4}\s*간략 해설|\Z)',answer_text,re.S)
        keys=answers_from_backticks(m.group(1) if m else '')
        ci=ai-1
        if ci<0 or cells[ci]['cell_type']!='code' or not keys: continue
        code=hide_answer_comments(source(cells[ci]),keys)
        code,keys=slotize_explicit(code,keys)
        prompt=get_prompt(cells,ci)
        n+=1
        out.append(dict(id=f'llm-{n}',title=question_title(cells,ci,f'LLM 문제 {n}'),prompt=prompt,code=code,answers=keys,explanation=explanation(answer_text),hint=safe_hint(hints(code,prompt),keys)))
    return out

def build_pairs(course_idx, course_id):
    cells=json.loads((ROOT/COURSES[course_idx][1]).read_text())['cells']; out=[]; n=0
    for ci,c in enumerate(cells):
        if c['cell_type']!='code': continue
        code=source(c)
        markers = code.count('???') + sum(len(re.findall(r'(?<!_)_{4}(?!_)', line)) for line in code.splitlines() if not line.lstrip().startswith('#'))
        if not markers: continue
        # Locate the following answer markdown; these notebooks pair each exercise cell with its key.
        ai=next((j for j in range(ci+1,min(ci+4,len(cells))) if cells[j]['cell_type']=='markdown' and ('정답' in source(cells[j]) or '답' in source(cells[j]))),None)
        if ai is None: continue
        atext=source(cells[ai]); sections=answer_sections(atext)
        keys=[a for a,_ in sections]
        if not keys:
            # Vision answer list uses a dedicated "??? 순서:" key.
            m=re.search(r'\?{3}\s*순서\s*[:：]\s*(.*?)(?=\n\s*#{1,4}\s*간략 해설|\Z)',atext,re.S|re.I)
            keys=answers_from_backticks(m.group(1) if m else '')
        if not keys: continue
        if course_id=='data': keys=split_compound_answers(code,keys)
        if markers > len(keys) and markers % len(keys) == 0:
            keys = keys * (markers // len(keys))
            sections = sections * (markers // len(sections)) if sections else sections
        code=hide_answer_comments(code,keys)
        code,keys=slotize_explicit(code,keys)
        n+=1
        prompt=get_prompt(cells,ci)
        exp='\n'.join(f'{i+1}. {e}' for i,(_,e) in enumerate(sections) if e) or explanation(atext)
        out.append(dict(id=f'{course_id}-{n}',title=question_title(cells,ci,f'{course_id.title()} 문제 {n}'),prompt=prompt,code=code,answers=keys,explanation=exp,hint=safe_hint(hints(code,prompt),keys)))
    return out

def build_ondevice():
    cells=json.loads((ROOT/COURSES[4][1]).read_text())['cells']; out=[]; n=0
    for i,c in enumerate(cells):
        if c['cell_type']!='markdown' or not re.search(r'^#{1,4}\s*문제\s*\d+',source(c),re.M): continue
        title=question_title(cells,i+1,f'On-device 문제 {n+1}')
        code_i=next((j for j in range(i+1,min(i+4,len(cells))) if cells[j]['cell_type']=='code'),None)
        if code_i is None: continue
        ai=next((j for j in range(code_i+1,min(code_i+4,len(cells))) if cells[j]['cell_type']=='markdown' and ('채워야 할 답' in source(cells[j]) or '정답' in source(cells[j]))),None)
        if ai is None: continue
        atext=source(cells[ai]); sections=answer_sections(atext)
        merged=[]; k=0
        while k<len(sections):
            answer,desc=sections[k]
            if k+1<len(sections) and answer.rstrip().endswith(',') and sections[k+1][0].lstrip().startswith('target='):
                answer=answer.rstrip()+' '+sections[k+1][0].lstrip();desc='\n'.join(x for x in (desc,sections[k+1][1]) if x);k+=1
            merged.append((answer,desc));k+=1
        sections=merged; keys=[a for a,_ in sections]
        if not keys: continue
        prompt='\n\n'.join(plain(source(cells[j])) for j in range(i+1,code_i) if cells[j]['cell_type']=='markdown')
        code=hide_answer_comments(source(cells[code_i]),keys)
        if re.search(r'\?{3,}|_{4,}', code):
            code,keys=slotize_explicit(code,keys)
            slots_ok=len(re.findall(r'%%BLANK_\d+%%',code))==len(keys)
        else:
            code,keys,slots_ok=slotize_ondevice(code,keys)
        if not slots_ok: print(f'WARNING: could not place all inline slots in {cid}-{n+1}: {title}')
        n+=1
        exp='\n'.join(f'{k+1}. {e}' for k,(_,e) in enumerate(sections) if e) or explanation(atext)
        out.append(dict(id=f'ondevice-{n}',title=plain(title),prompt=prompt,code=code,answers=keys,explanation=exp,hint=safe_hint(hints(code,prompt),keys)))
    return out

courses=[]
for idx,(name,filename,cid) in enumerate(COURSES):
    if cid=='llm': items=build_llm()
    elif cid=='ondevice': items=build_ondevice()
    else: items=build_pairs(idx,cid)
    for item in items: item['concept']=concept_summary(item)
    courses.append({'id':cid,'name':name,'source':filename,'questions':items})
payload=json.dumps({'courses':courses},ensure_ascii=False,indent=2)
OUT.write_text(payload+'\n')
(OUT.parent/'quiz-data.js').write_text('window.QUIZ_DATA = '+json.dumps({'courses':courses},ensure_ascii=False,separators=(',',':'))+';\n')
print('Wrote', OUT, 'and quiz-data.js')
for c in courses: print(f"{c['name']}: {len(c['questions'])} questions")
