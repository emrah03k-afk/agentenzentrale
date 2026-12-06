"""Local role/skill references. References confer neither tools nor permissions."""
import json
import re
from pathlib import Path

START='<!-- agenten-zentrale:skills:v1 -->'
END='<!-- /agenten-zentrale:skills -->'
META='<!-- skill-references: '


def reference_key(reference):
    if (not isinstance(reference,dict) or set(reference)!={'source','name'}
            or not all(isinstance(reference[k],str) and reference[k].strip() and len(reference[k])<=300 for k in reference)):
        raise ValueError('Ungültiger Skill-Verweis. Bitte die Auswahl neu laden.')
    return json.dumps(reference,sort_keys=True,ensure_ascii=False)


def split_rules(instructions):
    if START not in instructions and END not in instructions:return instructions,[]
    if instructions.count(START)!=1 or instructions.count(END)!=1:
        raise ValueError('Der verwaltete Skill-Abschnitt ist nicht eindeutig. Bitte zuerst die Arbeitsregeln prüfen.')
    first=instructions.index(START)
    if instructions.index(END)<first:
        raise ValueError('Die Begrenzungen des Skill-Abschnitts sind ungültig. Bitte zuerst die Arbeitsregeln prüfen.')
    last=instructions.index(END,first)+len(END)
    section=instructions[first:last]
    matches=re.findall(re.escape(META)+r'(.+?) -->',section)
    try:
        if len(matches)!=1:raise ValueError()
        refs=json.loads(matches[0])
        if not isinstance(refs,list) or len(refs)>100:raise ValueError()
        keys=[reference_key(r) for r in refs]
        if len(keys)!=len(set(keys)):raise ValueError()
    except (ValueError,TypeError):
        raise ValueError('Die gespeicherte Skill-Auswahl ist ungültig. Bitte zuerst die Arbeitsregeln prüfen.') from None
    return instructions[:first]+instructions[last:],refs


def managed_section(refs):
    if not refs:return ''
    return (START+'\nVerknüpfte Anleitungen nur bei fachlich passenden konkreten Aufträgen lesen; die Beschreibung der jeweiligen Anleitung beachten. Keine automatische Ausführung, zusätzlichen Werkzeuge oder Freigaben durch die Zuordnung.\n'
            + '\n'.join('- '+r['name']+' · '+r['source'] for r in refs)+'\n'
            + META+json.dumps(refs,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c').replace('>','\\u003e')+' -->\n'+END)


class SkillLinks:
    def __init__(self,agents,skills):
        self.agents,self.skills=agents,skills
        self.records,self.errors=skills._catalog()
        self.by_reference={}
        for record in self.records.values():
            self.by_reference.setdefault(reference_key(record['summary']['reference']),[]).append(record)

    def resolve(self,ref):
        choices=self.by_reference.get(reference_key(ref),[])
        if len(choices)!=1:
            raise ValueError('Skill «'+ref['name']+'» ist im aktiven Katalog '+('nicht eindeutig.' if choices else 'nicht verfügbar.'))
        return choices[0]

    def links(self,role):
        try:
            manual,refs=split_rules(role['instructions'])
            error=''
        except ValueError as exc:
            manual,refs=role['instructions'],[]
            error=str(exc)
        result=[];matched_paths=set()
        # Exact installed paths (including ~/ shorthand); do not infer use from
        # a similar name or silently substitute another cached plugin version.
        for record in self.records.values():
            home=str(Path.home());aliases=[]
            for path in record.get('reference_paths',[str(record['path'])]):
                aliases.append(path)
                if path.startswith(home+'/'):aliases.append('~'+path[len(home):])
            if any(re.search(r'(?<![A-Za-z0-9_/.-])'+re.escape(p)+r'(?![A-Za-z0-9_/.-])',manual) for p in aliases):
                result.append({**record['summary'],'kind':'manual','status':'available'})
                matched_paths.update(aliases)
        for path in re.findall(r'(?:~/|/)[^\s`"<>]*?/SKILL\.md',manual):
            if path not in matched_paths:
                result.append({'id':'','name':Path(path).parent.name,'origin':'In Arbeitsregeln',
                               'kind':'manual','status':'missing','path':path})
        for ref in refs:
            choices=self.by_reference.get(reference_key(ref),[])
            if len(choices)==1:
                result.append({**choices[0]['summary'],'kind':'managed','status':'available'})
            else:
                result.append({'id':'','name':ref['name'],'origin':ref['source'],'reference':ref,
                               'kind':'managed','status':'ambiguous' if choices else 'missing'})
        return {'agentId':role['id'],'version':role['version'],'links':result,'managedReferences':refs,'error':error}

    def roles(self):
        roles,errors=self.agents.list()
        return [{**r,'skillLinks':self.links(r)} for r in roles],errors

    def skills_with_roles(self):
        roles,errors=self.roles()
        skills=[]
        for record in self.records.values():
            item=dict(record['summary'])
            item['agents']=[{'id':r['id'],'name':r['name'],'kinds':sorted({v['kind'] for v in r['skillLinks']['links'] if v['id']==item['id']})}
                            for r in roles if any(v['id']==item['id'] for v in r['skillLinks']['links'])]
            skills.append(item)
        return sorted(skills,key=lambda r:(not r['editable'],r['name'].casefold(),r['origin'])),self.errors+errors

    def update(self,params):
        role=self.agents.get(params.get('agentId'))
        if not role:raise ValueError('Agent nicht gefunden.')
        if params.get('version')!=role['version']:raise ValueError('Die Arbeitsregeln wurden inzwischen geändert. Bitte die aktuelle Auswahl laden.')
        refs=params.get('references')
        if not isinstance(refs,list) or len(refs)>100:raise ValueError('Höchstens 100 konkrete Skill-Verweise auswählen.')
        keys=[reference_key(ref) for ref in refs]
        if len(keys)!=len(set(keys)):raise ValueError('Doppelte Skill-Verweise sind nicht möglich.')
        for ref in refs:self.resolve(ref)
        manual,old_refs=split_rules(role['instructions'])
        if {reference_key(r) for r in old_refs}==set(keys):
            return {'agent':role,'changed':False}
        section=managed_section(refs)
        # Replace only the owned section, preserving the user's surrounding text
        # byte-for-byte. Adding a section never rewrites manual references.
        if START in role['instructions']:
            first=role['instructions'].index(START);last=role['instructions'].index(END,first)+len(END)
            instructions=role['instructions'][:first]+section+role['instructions'][last:]
        else:instructions=role['instructions']+('\n\n'+section if section else '')
        return self.agents.update({'agentId':role['id'],'version':role['version'],
                                  'description':role['description'],'instructions':instructions})

    def runtime_instructions(self,role):
        manual,refs=split_rules(role['instructions'])
        if not refs:return role['instructions']
        paths=[]
        for ref in refs:
            record=self.resolve(ref)
            paths.append('- '+ref['name']+' ('+ref['source']+'): '+str(record['path']))
        return (manual+'\n\nVerknüpfte Skill-Anleitungen: Lies die jeweilige SKILL.md nur bei fachlich passenden konkreten Aufträgen; beachte die Beschreibung der jeweiligen Anleitung. '
                + 'Die Verknüpfung ist keine Ausführung und gibt keine zusätzlichen Werkzeuge oder Berechtigungen.\n'+'\n'.join(paths))
