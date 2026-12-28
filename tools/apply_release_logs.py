"""Remove variable diagnostics at every release warning/error call and guard both sinks."""
from pathlib import Path
import re
import json


def end_string(text, start):
    if text.startswith('"""', start):
        return text.index('"""', start + 3) + 3
    quote = text[start]
    i = start + 1
    while i < len(text):
        if text[i] == '\\':
            i += 2
        elif quote == '"' and text.startswith('${', i):
            i = end_group(text, i + 1)
        elif text[i] == quote:
            return i + 1
        else:
            i += 1
    raise ValueError('Unterminated Kotlin string')


def end_group(text, start):
    closing = {'(': ')', '{': '}', '[': ']'}[text[start]]
    i = start + 1
    while i < len(text):
        if text.startswith('//', i):
            i = text.find('\n', i)
            if i < 0: raise ValueError('Unterminated group')
        elif text.startswith('/*', i):
            i = text.index('*/', i + 2) + 2
        elif text[i] in '\"\'':
            i = end_string(text, i)
        elif text[i] in '({[':
            i = end_group(text, i)
        elif text[i] == closing:
            return i + 1
        else:
            i += 1
    raise ValueError('Unterminated Kotlin group')


def scrub(text, name):
    edits = []
    messages = set()
    pattern = re.compile(r'\b(?:Logger\.withTag\("[^"]*"\)|[A-Za-z_]\w*)\.(w|e|a)\s*([({])')
    for match in pattern.finditer(text):
        if edits and match.start() < edits[-1][1]: continue
        start = match.end() - 1
        end = end_group(text, start)
        if text[start] == '(':
            nxt = end
            while nxt < len(text) and text[nxt].isspace(): nxt += 1
            if nxt < len(text) and text[nxt] == '{': end = end_group(text, nxt)
        body = text[start:end]
        literals = re.findall(r'"([^"\n]*)"', body)
        message = next((s for s in literals if s and '$' not in s and '\\' not in s), None)
        # A literal nested in interpolation need not describe the operation. Use a stable site label.
        if '$' in body or not message or len(message) > 180:
            message = f'{"Warning" if match[1] == "w" else "Error"} in {name}'
        messages.add(message)
        receiver = match[0][:match[0].rfind('.' + match[1])]
        edits.append((match.start(), end, f'{receiver}.{match[1]} {{ {json.dumps(message)} }}'))
    for a, b, value in reversed(edits): text = text[:a] + value + text[b:]
    return text, messages, len(edits)


def apply(parent):
    allowed = set()
    count = 0
    for module in ('libpebble3', 'pebble', 'util', 'composeApp'):
        for source in ('commonMain', 'androidMain'):
            for path in sorted((parent.APP / module / 'src' / source).rglob('*.kt')):
                text, messages, sites = scrub(path.read_text(), path.stem.split('.')[0])
                if sites: path.write_text(text)
                allowed.update(messages)
                count += sites
    target = parent.APP / 'composeApp/src/commonMain/kotlin/coredevices/coreapp/util/ReleaseLogMessages.kt'
    target.write_text('package coredevices.coreapp.util\n\ninternal val releaseLogMessages = setOf(\n' +
                      ''.join('    ' + json.dumps(message) + ',\n' for message in sorted(allowed)) + ')\n')
    def r(path, old, new):
        count = (parent.APP / path).read_text().count(old)
        if count < 1: raise parent.ApplyError(f'{path}: missing logging anchor {old[:80]!r}')
        parent.edit(path, re.escape(old), lambda _: new, expect=count)
    path = 'composeApp/src/commonMain/kotlin/coredevices/coreapp/util/logging.kt'
    r(path, '    Logger.addLogWriter(KoinPlatform.getKoin().get<FileLogWriter>())', '''    Logger.setLogWriters(Logger.config.logWriterList.map { SafeReleaseLogWriter(it) })
    Logger.addLogWriter(KoinPlatform.getKoin().get<FileLogWriter>())''')
    r(path, 'LogEntry(severity, message, tag, throwable)', 'LogEntry(severity, safeReleaseMessage(message), "Orb", null)')
    r(path, 'sink.append("Error reading log file for bug report: $e / ${e.stackTraceToString()}")',
      'sink.append("Error reading log file for bug report")')
    # Wrap the platform writer before any application service can emit diagnostics.
    path = 'composeApp/src/androidMain/kotlin/coredevices/coreapp/MainApplication.kt'
    r(path, '        Logger.setMinSeverity(Severity.Warn)', '''        Logger.setLogWriters(Logger.config.logWriterList.map { coredevices.coreapp.util.SafeReleaseLogWriter(it) })
        Logger.setMinSeverity(Severity.Warn)''')
    print(f'Release diagnostics checked and made static at {count} warning/error sites.')
