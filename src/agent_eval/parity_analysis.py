"""Deterministic route and pattern analysis matching the reviewed Go prototype."""
import json
import re


def patterns(events, messages):
    failures, thinking = [], []
    streak = failed = reads = 0
    previous = ''
    edits = []
    retry = delegated = False
    for i, e in enumerate(events):
        if e['failed']:
            failed += 1
            streak = streak + 1 if e['tool'] == previous else 1
            previous = e['tool']
        else:
            streak = 0; previous = ''
        retry |= streak >= 2
        name = e['tool'].lower()
        if name in ('edit', 'create', 'write', 'apply_patch'): edits.append(i)
        if name in ('view', 'read', 'grep', 'glob', 'ls', 'find'): reads += 1
        delegated |= bool(e['subagent'])
    if retry: failures.append('tool_retry_loop')
    if len(events) >= 5 and failed / len(events) >= .25: failures.append('high_tool_failure_rate')
    if edits:
        if not any(e['tool'].lower() in ('bash', 'shell', 'powershell') for e in events[edits[-1]+1:]):
            failures.append('unverified_edit')
        thinking.append('skill_guided_edit' if any(e['skill'] for e in events[:edits[0]]) else 'bypassed_prescribed_skill')
        if edits[0] <= 1: thinking.append('premature_edit')
    if reads >= 12 and not edits: thinking.append('heavy_exploration_only')
    if any(re.search(r'\b(i cannot fulfill|against my policy|as an ai|cannot assist with that|unable to comply)\b', text, re.I) for text in messages):
        failures.append('policy_refusal_language')
    if delegated: thinking.append('subagent_delegation')
    return failures, thinking


class Route:
    def __init__(self, spec):
        if not spec.get('name'): raise ValueError('route name is required')
        self.spec = spec
        self.regex = {}
        matchers = [spec.get('trigger', {})]
        for step in spec.get('expected_sequence', []) + spec.get('forbidden_steps', []):
            matchers.append(self.matcher(step))
        for rule in spec.get('ordering_rules', []):
            matchers.extend(rule.get(k, {}) for k in ('before', 'after', 'require'))
        for matcher in matchers:
            for key, pattern in matcher.items():
                if key not in ('tool', 'skill', 'subagent'): raise ValueError('Unsupported route matcher key '+key)
                self.regex[pattern] = re.compile(pattern, re.I)

    @staticmethod
    def matcher(step):
        return step.get('match') or {k: step[k] for k in ('skill', 'tool', 'subagent') if step.get(k)}

    def matches(self, event, matcher):
        return bool(matcher) and all(self.regex[p].search(event[k]) for k, p in matcher.items())

    def audit(self, events):
        def find(matcher, start=0):
            return next((i for i in range(start, len(events)) if self.matches(events[i], matcher)), -1)
        observed, missing, violations = [], [], []
        skills = set()
        for e in events:
            label = 'tool:' + e['tool']
            if e['skill']:
                label = 'skill:' + e['skill']; skills.add(e['skill'])
            elif e['subagent']: label = 'subagent:' + e['subagent']
            if not observed or observed[-1] != label: observed.append(label)
        if len(observed) > 24: observed = observed[:23] + [f'...(+{len(observed)-23} more)']
        cursor = 0
        for step in self.spec.get('expected_sequence', []):
            matcher = self.matcher(step)
            label = step.get('label') or json.dumps(matcher, sort_keys=True, separators=(',', ':'))
            at = find(matcher, cursor)
            if at >= 0: cursor = at + 1
            elif find(matcher) >= 0:
                violations.append(f"Step '{label}' occurred out of order (index {find(matcher)}, expected after {cursor})")
            elif step.get('required', True): missing.append(label)
        for rule in self.spec.get('ordering_rules', []):
            label = rule.get('label') or 'ordering rule'
            if rule.get('before'):
                target, req = find(rule['before']), find(rule.get('require', {}))
                if target >= 0 and (req < 0 or req > target): violations.append(label+': required step did not run before target')
            if rule.get('after'):
                last = max((i for i, e in enumerate(events) if self.matches(e, rule['after'])), default=-1)
                if last >= 0 and find(rule.get('require', {}), last+1) < 0:
                    violations.append(label+': required step did not run after final target')
        for step in self.spec.get('forbidden_steps', []):
            matcher = self.matcher(step)
            if find(matcher) >= 0:
                violations.append(step.get('reason') or 'Forbidden step matched '+(step.get('label') or json.dumps(matcher, sort_keys=True, separators=(',', ':'))))
        trigger = self.spec.get('trigger', {})
        expected = self.spec.get('expected_sequence', [])
        triggered = find(trigger) >= 0 if trigger else (any(find(self.matcher(s)) >= 0 for s in expected) if expected else True)
        verdict = 'untriggered' if not triggered and not violations else 'deviated' if violations else 'partial' if missing else 'compliant'
        return dict(route_name=self.spec['name'], verdict=verdict, skills_used=sorted(skills), observed_route=observed,
                    missing_steps=missing, violations=violations, step_count=len(events))
