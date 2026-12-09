"""Explicitly paired, write-only phone diagnostics. No screen or account content."""
import handset_cloud
import hashlib
import json
import re
from datetime import datetime, timezone
from android_observations import CODES, timestamp

# Piggyback on a successful paired snapshot receipt; never a new request.
PIN_INTERRUPTION_CAPABILITY = 'pinProbeInterruptionReasonV1'

PIN_RESULTS = {'NO_WINDOW', 'NO_INPUT', 'INPUT_PRESENT', 'NUMERIC_PASSWORD_INPUT',
               'SET_TEXT_OFFERED', 'SENSITIVE_INPUT', 'INCOMPLETE',
               'KEYPAD_VISIBLE', 'KEYPAD_CLICK_OFFERED', 'KEYPAD_AMBIGUOUS',
               'LOGIN_SETUP_VISIBLE', 'LOGIN_DELETE_OFFERED', 'LOGIN_RESET_UNCONFIRMED',
               'LOGIN_DELETE_AMBIGUOUS', 'LOGIN_DELETE_SHARED_TARGET', 'LOGIN_DELETE_NO_ACTION',
               'LOGIN_DELETE_DISABLED', 'LOGIN_DELETE_LABEL_UNRECOGNIZED',
               'SYMBOL_LAYOUT_UNCONFIRMED', 'SYMBOL_NODE_UNAVAILABLE', 'SYMBOL_NODES_MULTIPLE', 'SYMBOL_NO_ACTION', 'SYMBOL_LABELLED_ACTION', 'SYMBOL_UNLABELLED_ACTION',
               'SYMBOL_DISABLED', 'SYMBOL_PARENT_ACTION_OBSERVED', 'SYMBOL_CLICK_FLAG_ONLY', 'SYMBOL_ACTION_ONLY', 'SYMBOL_LABELLED_PASSIVE', 'SYMBOL_UNLABELLED_PASSIVE'}

PIN_RESULTS.update({'KEYPAD_TEST_DELETE_REJECTED', 'KEYPAD_TEST_WAITING', 'KEYPAD_TEST_NO_STATE_CHANGE', 'KEYPAD_TEST_STATE_CYCLE_OBSERVED', 'KEYPAD_TEST_INTERRUPTED', 'KEYPAD_TEST_DIGIT_SENT', 'KEYPAD_TEST_DELETE_SENT', 'KEYPAD_TEST_DIGIT_REJECTED', 'KEYPAD_TEST_TIMEOUT'})

PIN_RESULTS.update({'LOCAL_PIN_HOME_VISIBLE', 'LOCAL_PIN_DIALOG_UNCHANGED', 'LOCAL_PIN_DIALOG_UNRECOGNIZED', 'LOCAL_PIN_DIALOG_BLOCKED', 'LOCAL_PIN_DIALOG_REPEATED', 'LOCAL_PIN_DIALOG_ACTION_FAILED', 'LOCAL_PIN_WAITING', 'LOCAL_PIN_ENTERING', 'LOCAL_PIN_ENTRY_SENT', 'LOCAL_PIN_RESULT_UNVERIFIED', 'LOCAL_PIN_INTERRUPTED', 'LOCAL_PIN_TIMEOUT', 'LOCAL_PIN_LAYOUT_CHANGED', 'LOCAL_PIN_TOUCH_CANCELLED', 'LOCAL_PIN_TOUCH_REJECTED'})

PIN_SYMBOL_FLAGS = {'enabled', 'labelled', 'clickableFlag', 'clickAction', 'nearbyParentAction'}

def validate_pin_symbol_flags(value, result):
    if not isinstance(value, dict) or set(value) != PIN_SYMBOL_FLAGS or any(type(v) is not bool for v in value.values()):
        raise ValueError('Invalid PIN symbol flags')
    if not value['enabled']:
        expected = 'SYMBOL_DISABLED'
    elif value['clickableFlag'] and value['clickAction']:
        expected = 'SYMBOL_LABELLED_ACTION' if value['labelled'] else 'SYMBOL_UNLABELLED_ACTION'
    elif value['nearbyParentAction']:
        expected = 'SYMBOL_PARENT_ACTION_OBSERVED'
    elif value['clickableFlag']:
        expected = 'SYMBOL_CLICK_FLAG_ONLY'
    elif value['clickAction']:
        expected = 'SYMBOL_ACTION_ONLY'
    else:
        expected = 'SYMBOL_LABELLED_PASSIVE' if value['labelled'] else 'SYMBOL_UNLABELLED_PASSIVE'
    if result != expected:
        raise ValueError('Inconsistent PIN symbol result')

PIN_EXERCISE_STAGES = ['DELETE_ACCEPTED', 'DELETE_REQUESTED', 'DIGIT_ACCEPTED', 'DIGIT_REQUESTED', 'WAITING']
PIN_EXERCISE_REASONS = ['ACCESS_DISABLED', 'DELETE_REJECTED', 'DELETE_TOUCH_CANCELLED', 'DIGIT_REJECTED', 'DIGIT_TOUCH_CANCELLED', 'EXCEPTION', 'NONE', 'ROOT_HIDDEN', 'ROOT_MISSING', 'ROOT_PACKAGE', 'ROOT_PROTECTED', 'ROOT_WINDOW', 'SCREEN_LOCKED', 'SERVICE_STOPPED', 'STATE_CYCLE', 'STATE_TIMEOUT', 'STOPPED', 'TARGET_ACTION_UNAVAILABLE', 'TARGET_BOUNDS_CHANGED', 'TARGET_CLASS_CHANGED', 'TARGET_HIDDEN', 'TARGET_ID_CHANGED', 'TARGET_MISSING', 'TARGET_PACKAGE', 'TARGET_PROTECTED', 'TARGET_REFRESH_FAILED', 'TARGET_WINDOW', 'TIMEOUT', 'USER_TOUCH', 'WINDOW_EVENT']

def validate_pin_exercise_trace(value, result):
    if not isinstance(value, dict) or set(value) != {'stage', 'reason'}:
        raise ValueError('Invalid exercise trace fields')
    stage, reason = value['stage'], value['reason']
    if not isinstance(stage, str) or stage not in PIN_EXERCISE_STAGES or not isinstance(reason, str) or reason not in PIN_EXERCISE_REASONS:
        raise ValueError('Invalid exercise trace values')
    if reason == 'DIGIT_TOUCH_CANCELLED' and (result != 'KEYPAD_TEST_INTERRUPTED' or stage != 'DIGIT_ACCEPTED'):
        raise ValueError('Inconsistent touch cancellation')
    if reason == 'DELETE_TOUCH_CANCELLED' and (result != 'KEYPAD_TEST_INTERRUPTED' or stage != 'DELETE_ACCEPTED'):
        raise ValueError('Inconsistent delete touch cancellation')
    if not result.startswith('KEYPAD_TEST_'):
        raise ValueError('Exercise trace on unrelated result')
    expected = {
        'KEYPAD_TEST_STATE_CYCLE_OBSERVED': ('DELETE_ACCEPTED', 'STATE_CYCLE'),
        'KEYPAD_TEST_DIGIT_REJECTED': ('DIGIT_REQUESTED', 'DIGIT_REJECTED'),
        'KEYPAD_TEST_DELETE_REJECTED': ('DELETE_REQUESTED', 'DELETE_REJECTED'),
    }
    if result in expected and (stage, reason) != expected[result]:
        raise ValueError('Inconsistent exercise result')
    terminal = {'STATE_CYCLE': 'KEYPAD_TEST_STATE_CYCLE_OBSERVED', 'DIGIT_REJECTED': 'KEYPAD_TEST_DIGIT_REJECTED',
                'DELETE_REJECTED': 'KEYPAD_TEST_DELETE_REJECTED', 'TIMEOUT': 'KEYPAD_TEST_TIMEOUT',
                'STATE_TIMEOUT': 'KEYPAD_TEST_NO_STATE_CHANGE'}
    if reason in terminal and result != terminal[reason]:
        raise ValueError('Inconsistent exercise reason')

PIN_DIALOG_PHASES = {'BEFORE_PIN', 'AFTER_PIN'}
PIN_DIALOG_OWNERS = {'DEGIRO', 'SYSTEM_UI', 'SAMSUNG_BIOMETRICS', 'OTHER'}
PIN_DIALOG_STAGES = {'OWNER_CHECK', 'MARKER_CHECK'}
PIN_DIALOG_BOOLS = {'systemVerified', 'degiroContext', 'degiroLabel', 'biometricLabel', 'cancelLabel', 'cancelAmbiguous'}

PIN_DIALOG_ROOT_KINDS = {'EMPTY', 'BOB', 'DEGIRO', 'SYSTEM_UI', 'SAMSUNG_BIOMETRICS', 'ANDROID_FRAMEWORK', 'PERMISSION_CONTROLLER', 'OTHER', 'UNAVAILABLE', 'AMBIGUOUS'}
PIN_DIALOG_FINGERPRINT_PROGRESS = {'NOT_REQUESTED', 'REQUESTED', 'ACCEPTED_WAIT', 'ACCEPTED_EXPIRED', 'RETURNED'}

PIN_DIALOG_DEGIRO_SCANS = {'NOT_SEEN', 'WAIT_FOCUS', 'NO_MARKERS', 'NOTICE_TEXT_ONLY', 'CLOSE_ONLY', 'NOTICE_MATCH', 'OTHER_MARKERS'}
PIN_DIALOG_PACKAGE_RESOLUTIONS = {'INSTALLED_SYSTEM', 'INSTALLED_APP', 'NOT_RESOLVED'}
PIN_MARKET_STATUSES = {'NOT_OBSERVED', 'NOT_DEGIRO', 'UNFOCUSED',
    'MARKER_COUNT_EXCEEDED', 'INCOMPLETE_TREE', 'PROTECTED_INPUT', 'PASSWORD_FIELD', 'SENSITIVE_EDITOR', 'SENSITIVE_CONTAINER', 'UNKNOWN_EDITOR', 'BLOCKED_DIALOG',
    'SEARCH_PROMPT_MISSING', 'MARKET_CONTEXT_MISSING', 'SETTLING', 'VERIFIED'}

def _valid_package_identifier(name):
    # Keep the prior ASCII grammar without backtracking on device-supplied text.
    # Check the total bound before splitting; validate the segments in one pass.
    if not isinstance(name, str) or len(name) > 200:
        return False
    parts = name.split('.')
    if not 2 <= len(parts) <= 16:
        return False
    for part in parts:
        if not part or not ('A' <= part[0] <= 'Z' or 'a' <= part[0] <= 'z'):
            return False
        if any(not ('A' <= char <= 'Z' or 'a' <= char <= 'z' or
                    '0' <= char <= '9' or char == '_') for char in part[1:]):
            return False
    return True

def validate_pin_owner_context(value, owner, stage):
    expected = {'rootKind', 'focusedKind', 'sameWindow', 'fingerprintProgress'}
    if stage != 'OWNER_CHECK' or not isinstance(value, dict) or not expected <= set(value) or not set(value) <= expected | {'packageEvidence', 'lastDegiroScan'}:
        raise ValueError('Invalid owner context fields')
    for key, allowed in (('rootKind', PIN_DIALOG_ROOT_KINDS - {'UNAVAILABLE', 'AMBIGUOUS'}),
                         ('focusedKind', PIN_DIALOG_ROOT_KINDS),
                         ('fingerprintProgress', PIN_DIALOG_FINGERPRINT_PROGRESS)):
        if not isinstance(value[key], str) or value[key] not in allowed:
            raise ValueError('Invalid owner context enum')
    if type(value['sameWindow']) is not bool:
        raise ValueError('Invalid owner context window flag')
    mapped = value['rootKind'] if value['rootKind'] in PIN_DIALOG_OWNERS else 'OTHER'
    if mapped != owner:
        raise ValueError('Inconsistent owner context')
    if value['focusedKind'] == 'AMBIGUOUS' and value['sameWindow']:
        raise ValueError('Ambiguous owner context cannot match one window')
    if 'lastDegiroScan' in value and (not isinstance(value['lastDegiroScan'], str) or value['lastDegiroScan'] not in PIN_DIALOG_DEGIRO_SCANS):
        raise ValueError('Invalid preceding DEGIRO scan stage')
    if 'packageEvidence' in value:
        evidence = value['packageEvidence']
        if value['rootKind'] != 'OTHER' or owner != 'OTHER' or not isinstance(evidence, dict) or set(evidence) != {'name', 'resolution'}:
            raise ValueError('Invalid rejected package metadata')
        name = evidence['name']
        if not _valid_package_identifier(name):
            raise ValueError('Invalid rejected package identifier')
        if not isinstance(evidence['resolution'], str) or evidence['resolution'] not in PIN_DIALOG_PACKAGE_RESOLUTIONS:
            raise ValueError('Invalid rejected package resolution')

def validate_pin_dialog_check(value, result):
    expected = {'phase', 'owner', 'stage'} | PIN_DIALOG_BOOLS
    if result != 'LOCAL_PIN_DIALOG_UNRECOGNIZED' or not isinstance(value, dict) or set(value) not in (expected, expected | {'ownerContext'}):
        raise ValueError('Invalid login dialog diagnostic fields')
    for key, allowed in (('phase', PIN_DIALOG_PHASES), ('owner', PIN_DIALOG_OWNERS), ('stage', PIN_DIALOG_STAGES)):
        if not isinstance(value[key], str) or value[key] not in allowed:
            raise ValueError('Invalid login dialog diagnostic enum')
    if any(type(value[k]) is not bool for k in PIN_DIALOG_BOOLS):
        raise ValueError('Invalid login dialog diagnostic flags')
    if value['cancelLabel'] and value['cancelAmbiguous']:
        raise ValueError('Conflicting login dialog negative labels')
    if value['stage'] == 'OWNER_CHECK':
        if value['owner'] == 'DEGIRO' or any(value[k] for k in PIN_DIALOG_BOOLS):
            raise ValueError('Owner rejection cannot contain inspected marker evidence')
    elif value['owner'] == 'OTHER' or (value['owner'] == 'DEGIRO' and
            (value['systemVerified'] or not value['degiroContext'])) or (value['owner'] != 'DEGIRO' and not value['systemVerified']):
        raise ValueError('Invalid inspected dialog owner')
    if 'ownerContext' in value:
        validate_pin_owner_context(value['ownerContext'], value['owner'], value['stage'])
    return dict(value)

def validate_pin_probe(value, now):
    required = {'runId', 'endedAt', 'result', 'completed'}
    if not isinstance(value, dict):
        raise ValueError('Invalid PIN probe fields')
    base = set(value) - {'marketStatus', 'interruptionReason'}
    if 'interruptionReason' in value and (
            value.get('result') != 'LOCAL_PIN_INTERRUPTED' or
            type(value['interruptionReason']) is not str or
            value['interruptionReason'] not in {'USER_TOUCH', 'WINDOW_EVENT', 'SCREEN_LOCKED',
                'ACCESS_DISABLED', 'SERVICE_STOPPED', 'EXCEPTION', 'STOPPED', 'OTHER'}):
        raise ValueError('Invalid local interruption reason')
    if base not in (required, required | {'symbolFlags'}, required | {'exerciseTrace'}, required | {'dialogCheck'}):
        raise ValueError('Invalid PIN probe fields')
    if 'marketStatus' in value and (type(value['marketStatus']) is not str or
            value['marketStatus'] not in PIN_MARKET_STATUSES or
            not isinstance(value.get('result'), str) or
            not value['result'].startswith('LOCAL_PIN_')):
        raise ValueError('Invalid PIN market stage')
    if not isinstance(value['runId'], str) or not re.fullmatch('[a-f0-9]{32}', value['runId']):
        raise ValueError('Invalid PIN probe ID')
    if not isinstance(value['result'], str) or value['result'] not in PIN_RESULTS:
        raise ValueError('Invalid PIN probe result')
    if type(value['completed']) is not bool:
        raise ValueError('Invalid PIN probe state')
    at = timestamp(value['endedAt'])
    if not -60 <= (now-at).total_seconds() <= 86400:
        raise ValueError('Expired PIN probe')
    if 'symbolFlags' in value:
        validate_pin_symbol_flags(value['symbolFlags'], value['result'])
    if 'exerciseTrace' in value:
        validate_pin_exercise_trace(value['exerciseTrace'], value['result'])
    if 'dialogCheck' in value:
        validate_pin_dialog_check(value['dialogCheck'], value['result'])
    return dict(value)

BOOLS=('serviceEnabled','serviceConnectedInProcess','textAccess','windowAccess','running','pendingRun')

DETAIL_STATES=frozenset(('SENDING','SAVED','NO_NEW','DEFERRED','LIMIT','BLOCKED','NOT_READY','NOT_CONFIRMED','ACK_MISMATCH'))

def validate_detail_transfer(value, now):
    """Only a fixed aggregate from an opted-in device, never its local UI text."""
    if not isinstance(value,dict) or set(value)!={'state','saved','deferred','at'}:
        raise ValueError('Invalid detail transfer fields')
    if not isinstance(value['state'],str) or value['state'] not in DETAIL_STATES:
        raise ValueError('Invalid detail transfer state')
    for field in ('saved','deferred'):
        if type(value[field]) is not int or not 0<=value[field]<=120:
            raise ValueError('Invalid detail transfer count')
    at=timestamp(value['at'])
    if not -60 <= (now-at).total_seconds() <= 86400:
        raise ValueError('Stale detail transfer status')
    return dict(value)

WORKFLOW_REASONS = {'NONE','USER_STOP','SCREEN_LOCKED','USER_INTERRUPTED','APP_CHANGED','PROTECTED_VIEW','CONNECTION_ERROR','TIMEOUT','AMBIGUOUS_TARGET','ACTION_REJECTED','SERVICE_INTERRUPTED','NO_LOCAL_PLAN','AI_UNCONFIRMED','SCREEN_UNSTABLE','OTHER'}

def validate_workflow(value, now):
    required = {'state', 'source', 'confirmed', 'total', 'at'}
    if not isinstance(value, dict) or not required <= set(value) <= required | {'reason', 'favoritesClickAttempts', 'favoritesObservations'}:
        raise ValueError('Invalid workflow fields')
    if 'favoritesObservations' in value:
        counts = value['favoritesObservations']
        allowed = {'NO_WINDOW', 'OTHER_WINDOW', 'TREE_CHANGED', 'TREE_DEPTH_LIMIT', 'TREE_CHILD_LIMIT',
                   'TREE_NODE_LIMIT', 'PROTECTED_FRAME', 'EMPTY_FRAME', 'LABEL_MISSING', 'LABEL_PASSIVE',
                   'OCR_TAB_FOUND', 'OCR_TAB_MISSING', 'OCR_UNAVAILABLE', 'AMBIGUOUS', 'TARGET_READY', 'WINDOW_CHANGED_BEFORE_ACTION', 'CLICK_ACCEPTED', 'CLICK_REJECTED'}
        allowed.update({'WORD_PASSWORT', 'WORD_PASSWORD', 'WORD_PASSCODE', 'WORD_PIN', 'WORD_TAN', 'WORD_FINGERABDRUCK', 'WORD_BIOMETRIC', 'WORD_ANMELDEN', 'WORD_KAUFEN', 'WORD_VERKAUFEN', 'WORD_BUY', 'WORD_SELL', 'WORD_ORDER', 'WORD_ÜBERWEISEN', 'WORD_BEZAHLEN', 'WORD_LÖSCHEN', 'WORD_DELETE', 'WORD_UNINSTALL', 'WORD_DEINSTALLIEREN', 'WORD_BERECHTIGUNG', 'WORD_PERMISSION', 'WORD_INSTALLIEREN', 'WORD_SIGN_IN', 'WORD_TRANSFER_MONEY', 'WORD_PAY_NOW', 'WORD_LOGIN', 'PASSWORD_FIELD', 'VERIFICATION_CHALLENGE', 'BINDING_ORDER', 'NO_NAV_ANCHOR'})
        allowed.update({'VISUAL_CONTEXT', 'VISUAL_TOO_EARLY', 'VISUAL_LIMIT', 'VISUAL_PROTECTED', 'VISUAL_MARKET_MISSING', 'VISUAL_SENSITIVE', 'VISUAL_TARGET_AMBIGUOUS', 'VISUAL_ALREADY_SELECTED', 'VISUAL_API_UNSUPPORTED', 'VISUAL_READY', 'VISUAL_WAITING', 'VISUAL_GEOMETRY', 'VISUAL_CAPTURE_REQUESTED', 'VISUAL_FRAME_CHANGED', 'VISUAL_CLICK_ATTEMPT', 'VISUAL_GESTURE_COMPLETED', 'VISUAL_GESTURE_CANCELLED', 'SEMANTIC_CLICK_ATTEMPT'})
        allowed.update({'VISUAL_INPUT_BLOCK', 'VISUAL_ACTION_BLOCK', 'VISUAL_LABEL_BLOCK', 'VISUAL_FORM_BLOCK', 'VISUAL_REGION_BLOCK', 'VISUAL_METHOD_PAUSED', 'VISUAL_DESTINATION_CONFIRMED', 'VISUAL_CONTEXT_ALLOWED'})
        allowed.update({'VISUAL_ACTION_TRADE', 'VISUAL_ACTION_LAUNCHER', 'VISUAL_ACTION_CLEAR', 'VISUAL_ACTION_IDENTITY', 'VISUAL_ACTION_FORM', 'VISUAL_ACTION_OTHER', 'VISUAL_ACTION_REGION_OUTSIDE', 'VISUAL_ACTION_REGION_OVERLAP', 'VISUAL_ACTION_REGION_UNKNOWN'})
        allowed.update({'RETRY_REEVALUATE', 'RETRY_SEMANTIC', 'RETRY_CONTEXT_WAIT'})
        allowed.update({'FOCUSED_VISUAL_CONTEXT', 'FOCUSED_VISUAL_GEOMETRY', 'FOCUSED_VISUAL_TARGET_OVERLAP', 'FOCUSED_VISUAL_COMPETING_CONTROL', 'FOCUSED_VISUAL_ANCHORS', 'FOCUSED_VISUAL_READY', 'FOCUSED_VISUAL_TEXT', 'FOCUSED_VISUAL_CLICK'})
        allowed.update({'FAVORITES_SYSTEM_UNKNOWN', 'FAVORITES_SYSTEM_CROP_OVERLAP', 'FAVORITES_SYSTEM_CROP_CLEAR',
                        'FAVORITES_POINT_OUTSIDE_APP', 'FAVORITES_CAPTION_ONLY'})
        allowed.update({'STAR_THIN_AREA_RETAINED', 'STAR_CAPTION_MISALIGNED', 'STAR_COMPONENT_AT_EDGE', 'STAR_COMBINED_CLEAR_AREAS', 'STAR_NO_UNIQUE_MATCH', 'STAR_NO_LIGHT_PIXELS', 'STAR_MULTIPLE_MATCHES', 'STAR_OUTLINE_MISSING', 'STAR_CROP_SIZE', 'FAVORITES_TAP_STAR', 'FAVORITES_CONFIRMED_STAR', 'FAVORITES_TAP_SELECT', 'FAVORITES_CONFIRMED_SELECT', 'FAVORITES_TAP_SEMANTIC', 'FAVORITES_TAP_LABEL', 'FAVORITES_TAP_CENTER', 'FAVORITES_TAP_UPPER_INTERIOR', 'FAVORITES_TAP_LEGACY_OCR', 'FOCUSED_METHOD_READY', 'FOCUSED_METHOD_EXHAUSTED', 'FAVORITES_PREVIOUS_UNCONFIRMED', 'FAVORITES_CONFIRMED_SEMANTIC', 'FAVORITES_CONFIRMED_LABEL', 'FAVORITES_CONFIRMED_CENTER', 'FAVORITES_CONFIRMED_UPPER_INTERIOR', 'FAVORITES_CONFIRMED_LEGACY_OCR'})
        allowed.update({'FOCUSED_BLOCK_UNKNOWN_BOUNDS', 'FOCUSED_BLOCK_MARGIN', 'FOCUSED_BLOCK_ANCESTOR', 'FOCUSED_BLOCK_DESCENDANT', 'FOCUSED_BLOCK_OTHER', 'FOCUSED_BLOCK_SENSITIVE', 'FOCUSED_ADJACENT_ALLOWED', 'FOCUSED_LAYOUT_ALLOWED', 'FOCUSED_DISJOINT_CLIPPED','FOCUSED_CLEAR_CROP'})
        allowed.update({'FOCUSED_ANCHOR_LEFT_MISSING', 'FOCUSED_ANCHOR_RIGHT_MISSING', 'FOCUSED_ANCHOR_LEFT_AMBIGUOUS', 'FOCUSED_ANCHOR_RIGHT_AMBIGUOUS', 'FOCUSED_ANCHOR_NESTED'})
        allowed.update({'FOCUSED_BLOCK_KIND_LAYOUT', 'FOCUSED_BLOCK_KIND_WEB', 'FOCUSED_BLOCK_KIND_WIDGET', 'FOCUSED_BLOCK_KIND_OTHER', 'FOCUSED_BLOCK_HAS_CLICK', 'FOCUSED_BLOCK_NO_CLICK', 'FOCUSED_BLOCK_PARENT_UNKNOWN', 'FOCUSED_BLOCK_UNNAMED', 'FOCUSED_BLOCK_NAMED', 'FOCUSED_BLOCK_COVERS_TARGET', 'FOCUSED_BLOCK_PARTIAL_TARGET', 'FOCUSED_MULTIPLE_BLOCKERS'})
        allowed.update({'ACTION_TARGET_MISSING', 'ACTION_ROOT_MISSING', 'ACTION_APP_CHANGED', 'ACTION_WINDOW_CHANGED', 'FOCUSED_PARTIAL_CLICK_NEIGHBOR', 'FOCUSED_PARTIAL_CLICK_LAUNCHER', 'FOCUSED_PARTIAL_CLICK_OTHER_NAMED', 'FOCUSED_PARTIAL_CLICK_UNNAMED'})
        # Android 11507 reports only these fixed post-click observations.
        allowed.update({'FIRST_SELECT_OFFERED', 'FIRST_SELECT_ABSENT', 'FIRST_SELECT_CONTEXT_READY',
                        'FIRST_SELECT_CONTEXT_MISSING', 'OCR_CROP_EMPTY', 'OCR_CROP_NO_TAB',
                        'OCR_CROP_AMBIGUOUS', 'OCR_CROP_INVALID_BOX'})
        allowed.update('FIRST_TAP_WINDOW_' + kind for kind in ('DEGIRO', 'MISSING', 'CAPTURE', 'BOB', 'SYSTEM', 'OTHER'))
        allowed.update({'FAVORITES_WINDOW_MISSING','FAVORITES_WINDOW_CAPTURE','FAVORITES_WINDOW_BOB','FAVORITES_WINDOW_SYSTEM','FAVORITES_WINDOW_OTHER','FAVORITES_WINDOW_RETURNED'})
        allowed.update({'POST_CLICK_ROOT_MISSING', 'POST_CLICK_APP_CHANGED', 'POST_CLICK_WINDOW_CHANGED', 'POST_CLICK_WINDOW_SAME', 'POST_CLICK_TARGET_SELECTED', 'POST_CLICK_TARGET_UNSELECTED', 'POST_CLICK_DESTINATION_VISIBLE', 'POST_CLICK_DESTINATION_MISSING'})
        if not isinstance(counts, dict) or not counts.keys() <= allowed or any(
                type(n) is not int or not 1 <= n <= 65535 for n in counts.values()):
            raise ValueError('Invalid favorites observations')
    if 'favoritesClickAttempts' in value:
        attempts = value['favoritesClickAttempts']
        if type(attempts) is not int or not 0 <= attempts <= 1000:
            raise ValueError('Invalid favorites click count')
    if not isinstance(value.get('reason', 'NONE'), str) or value.get('reason', 'NONE') not in WORKFLOW_REASONS:
        raise ValueError('Invalid workflow reason')
    if value['state'] not in ('STARTED', 'SUCCEEDED', 'STOPPED') or value['source'] not in ('NONE', 'LOCAL', 'CACHE', 'AI'):
        raise ValueError('Invalid workflow state')
    if type(value['confirmed']) is not int or type(value['total']) is not int or not 0 <= value['confirmed'] <= value['total'] <= 48:
        raise ValueError('Invalid workflow counts')
    if value['state'] == 'SUCCEEDED' and (value['total'] == 0 or value['confirmed'] != value['total']):
        raise ValueError('Unconfirmed workflow success')
    at = timestamp(value['at'])
    if at.year < 2020 or (now-at).total_seconds() < -60:
        raise ValueError('Invalid workflow time')
    return dict(value)



RAM_FIELDS = {'phase','startedAt','finishedAt','durationSec','endReason','sampleIntervalSec',
              'sampleCount','startPssMiB','sampledPeakPssMiB','endPssMiB',
              'sampledPeakJavaHeapMiB'}
RAM_PHASES = {'GOLD_LIST','PRODUCT_DETAILS','SINGLE_PAGE'}
RAM_REASONS = {'STOPPED','TIMEOUT','ATTEMPT_LIMIT','CLOCK_CHANGED','REPLACED'}

def validate_degiro_ram(value, now):
    """Fixed, bounded process-memory counters only; reject arbitrary phone data."""
    if not isinstance(value, dict) or set(value) != RAM_FIELDS:
        raise ValueError('Invalid RAM telemetry fields')
    if (type(value['phase']) is not str or type(value['endReason']) is not str or
            value['phase'] not in RAM_PHASES or value['endReason'] not in RAM_REASONS):
        raise ValueError('Invalid RAM telemetry enums')
    start = timestamp(value['startedAt'])
    end = timestamp(value['finishedAt'])
    if start > end or not -60 <= (now-end).total_seconds() <= 86400:
        raise ValueError('RAM telemetry time out of bounds')
    if type(value['durationSec']) is not int or not 0 <= value['durationSec'] <= 3600:
        raise ValueError('Invalid RAM duration')
    if type(value['sampleIntervalSec']) is not int or value['sampleIntervalSec'] != 3:
        raise ValueError('Invalid RAM sample interval')
    count = value['sampleCount']
    if type(count) is not int or not 0 <= count <= 1300:
        raise ValueError('Invalid RAM sample count')
    for field in ('startPssMiB','sampledPeakPssMiB','endPssMiB','sampledPeakJavaHeapMiB'):
        v = value[field]
        if v is not None and (type(v) not in (int,float) or not 0 <= v <= 32768 or v != v):
            raise ValueError('Invalid RAM counter')
    first, peak, last = (value[k] for k in ('startPssMiB','sampledPeakPssMiB','endPssMiB'))
    if count == 0:
        if any(value[k] is not None for k in ('startPssMiB','sampledPeakPssMiB',
                                               'endPssMiB','sampledPeakJavaHeapMiB')):
            raise ValueError('Unmeasured RAM cannot have values')
    elif None in (first, peak, last) or first > peak or last > peak:
        raise ValueError('Inconsistent sampled RAM')
    return dict(value)

def validate_native_research(value, observed):
    """Only bounded timestamps and scheduler state; no report or execution claim."""
    from zoneinfo import ZoneInfo
    fields = {'enabled', 'scheduled', 'lastStartMs', 'lastWindowMs'}
    if not isinstance(value, dict) or set(value) not in (fields, fields | {'pairingPublicKey'}):
        raise ValueError('Invalid native research receipt fields')
    if 'pairingPublicKey' in value:
        import base64
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        public = value['pairingPublicKey']
        if value.get('enabled') is not True or not isinstance(public, str) or len(public) != 392:
            raise ValueError('Invalid research public key')
        raw = base64.b64decode(public, validate=True)
        key = serialization.load_der_public_key(raw)
        if (not isinstance(key, rsa.RSAPublicKey) or key.key_size != 2048 or key.public_numbers().e != 65537
                or key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo) != raw):
            raise ValueError('Invalid research public key')
    if any(type(value[k]) is not bool for k in ('enabled', 'scheduled')):
        raise ValueError('Invalid native research scheduler flags')
    if value['scheduled'] and not value['enabled']:
        raise ValueError('Inconsistent native research scheduler flags')
    start, window = value['lastStartMs'], value['lastWindowMs']
    for at in (start, window):
        if at is not None and (type(at) is not int or
                not 1577836800000 <= at <= int(observed.timestamp()*1000)+60000):
            raise ValueError('Invalid native research receipt time')
    if window is not None:
        if start is None or window > start:
            raise ValueError('Inconsistent native research receipt time')
        local = datetime.fromtimestamp(window/1000, ZoneInfo('Europe/Zurich'))
        if local.weekday() >= 5 or local.hour != 20:
            raise ValueError('Invalid native research window')
    return dict(value)


def validate_report(value, now=None):
    now=now or datetime.now(timezone.utc)
    expected={'reportId','observedAt','appVersionCode','lastCode','lastEventAt',*BOOLS}
    optional={'pinProbe','detailTransfer','workflow','workflowRepair','degiroRam','runDelivery','formTest','nativeResearch'}
    if not isinstance(value,dict) or not expected <= set(value) or not set(value) <= expected | optional:
        raise ValueError('Invalid diagnostic fields')
    if not isinstance(value['reportId'],str) or not re.fullmatch('[a-f0-9]{32}',value['reportId']):raise ValueError('Invalid report ID')
    version=value['appVersionCode']
    if type(version) is not int or not 1<=version<=2100000000:raise ValueError('Invalid version')
    if any(type(value[k]) is not bool for k in BOOLS):raise ValueError('Invalid state')
    at=timestamp(value['observedAt'])
    if not -60<=(now-at).total_seconds()<=86400:raise ValueError('Expired diagnostic')
    if not isinstance(value['lastCode'],str) or value['lastCode'] not in CODES|{'NONE','OTHER'}:raise ValueError('Invalid code')
    if value['lastEventAt'] is not None:
        event=timestamp(value['lastEventAt'])
        if event.year<2020 or (now-event).total_seconds() < -60:raise ValueError('Invalid event time')
    if 'formTest' in value:
        event=value['formTest']
        stages='NAVIGATION OPEN_FORM VERIFY_FORM ORDER_TYPE CHOOSE_STOP WRITE_STOP VERIFY_STOP WRITE_QUANTITY VERIFY_QUANTITY WAIT_OWNER SUBMIT_ORDER DONE'.split()
        codes='ACCEPTED ANSICHT_GESCHUETZT ANSICHT_GEWECHSELT ANSICHT_NICHT_LESBAR ANSICHT_UNVOLLSTAENDIG ANZAHL_EINGABE_NICHT_BESTAETIGT ANZAHL_FELD_NICHT_EINDEUTIG APP_WECHSEL ATTEMPTED DIENST_GESTOPPT ENTERED FELDAKTION_ABGELEHNT FENSTER_FEHLT ISIN_ODER_ANSICHT_NICHT_EINDEUTIG KEYBOARD_STILL_VISIBLE KEYBOARD_CONTEXT_UNVERIFIED KEYBOARD_HIDE_REJECTED KAUFLIMIT_FEHLT KAUF_BUTTON_NICHT_EINDEUTIG KAUF_NICHT_BESTAETIGT ORDERMASKE_NICHT_ERKANNT ORDERTYP_DIALOG_NICHT_ERKANNT ORDERTYP_FEHLT ORDERTYP_UNKLAR PARALLELER_AUFTRAG PREISFELD_FEHLT PREIS_GEAENDERT PRODUKT_DETAIL_NICHT_ERKANNT PRODUKT_ISIN_NICHT_ERKANNT REJECTED SCREEN_LOCKED STARTED STOP_EINGABE_NICHT_BESTAETIGT STOP_FELD_NICHT_EINDEUTIG STOP_LOSS_NICHT_AUSGEWAEHLT STOP_LOSS_OPTION_FEHLT USER_STOP VERKAUFSFORM_NICHT_ERKANNT VERKAUF_BUTTON_NICHT_EINDEUTIG VERKAUF_NICHT_BESTAETIGT VORBEREITET VORSCHAU_KLICK VORSCHAU_SICHTBAR VORSCHAU_NICHT_ERREICHT ZEITLIMIT'.split()
        codes += (
            'KEIN_GEPRUEFTER_VERKAUFSENTWURF ORDER_STOP_NICHT_VERIFIZIERT '
            'ORDER_STUECKZAHL_NICHT_VERIFIZIERT ORDER_BESTAETIGUNG_MANUELL '
            'ORDER_BUTTON_UNEINDEUTIG ORDER_BUTTON_MEHRFACH ORDER_FREIGABE_UNGUELTIG '
            'LAB_FELDER_GEPRUEFT LAB_ORDER_READY_NOT_SENT LABOR_ORDER_GESPERRT '
            'LABOR_IN_RELEASE_GESPERRT ORDER_SENDUNG_UNBESTAETIGT ORDER_BUTTON_ABGELEHNT'
        ).split()
        if (not isinstance(event,dict) or set(event)-{'trace'}!={'id','at','side','stage','code','click'} or
                not isinstance(event['id'],str) or not re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}',event['id']) or
                event['side'] not in ('BUY','SELL') or event['click'] not in ('NONE','ATTEMPTED','ACCEPTED','REJECTED') or
                event['stage'] not in stages or
                event['code'] not in codes or
                not -60 <= (at-timestamp(event['at'])).total_seconds() <= 86400):
            raise ValueError('Invalid form test observation')
        if 'trace' in event:
            trace=event['trace']
            allowed=codes+'TREE_NODE_LIMIT TREE_DEPTH_LIMIT TREE_CHILD_LIMIT TREE_CHANGED TREE_LOADING BUY_TOUCH_COMPLETED BUY_TOUCH_CANCELLED PREVIEW_TOUCH_COMPLETED PREVIEW_TOUCH_CANCELLED PREVIEW_FORM_STILL_FOCUSED PREVIEW_BUTTON_STILL_VISIBLE PREVIEW_SCREEN_UNCLASSIFIED SUMMARY_RECOGNIZED SUMMARY_SCROLL_1 SUMMARY_SCROLL_2 SUMMARY_SCROLL_3 SUMMARY_SCROLL_4 SUMMARY_SCROLL_REJECTED SUMMARY_FOOTER_NOT_VISIBLE SUMMARY_CONFIRM_BUTTON_VISIBLE BUDGET_PREVIEW_MODE BUDGET_FORM_MODE KEYBOARD_BROKER_WINDOW_RECOVERED KEYBOARD_HIDE_REQUESTED KEYBOARD_HIDDEN KEYBOARD_ALREADY_HIDDEN TYPE_LABEL_MISSING PLACE_LABEL_MISSING QUANTITY_LABEL_MISSING TABS_FOUND FORM_LABELS_MISSING BUY_TAB_MISSING BUY_TAB_AMBIGUOUS SELL_TAB_MISSING SELL_TAB_AMBIGUOUS TAB_GEOMETRY_INVALID SELL_SELECTED PROOF_STALE_OR_CHANGED IMAGE_API_UNAVAILABLE IMAGE_RATE_LIMIT IMAGE_SECURE_WINDOW IMAGE_INVALID_WINDOW IMAGE_REQUEST_FAILED IMAGE_BUFFER_FAILED IMAGE_SIZE_MISMATCH TABS_OUTSIDE_IMAGE SELL_RED_VISIBLE BUY_GREEN_MISSING BUY_GREEN_CONFIRMED IMAGE_READ_FAILED'.split()
            if not isinstance(trace,list) or not 1<=len(trace)<=40:
                raise ValueError('Invalid form test trace length')
            for step in trace:
                if not isinstance(step,str) or len(step)>80:
                    raise ValueError('Invalid form test trace entry')
                stage,_,reason=step.partition('/')
                if stage not in stages or reason not in allowed:
                    raise ValueError('Invalid form test trace entry')
    if 'runDelivery' in value:
        delivery=value['runDelivery']
        if (not isinstance(delivery,dict) or
                set(delivery)!={'currentPending','currentConfirmed','archivedPending'} or
                type(delivery['currentPending']) is not bool or
                type(delivery['currentConfirmed']) is not bool or
                (delivery['currentPending'] and delivery['currentConfirmed']) or
                type(delivery['archivedPending']) is not int or
                not 0<=delivery['archivedPending']<=100000):
            raise ValueError('Invalid run delivery summary')
        if value['pendingRun'] != (delivery['currentPending'] or delivery['archivedPending']>0):
            raise ValueError('Inconsistent run delivery summary')
    if 'workflowRepair' in value:
        repair = value['workflowRepair']
        keys = {'id', 'state', 'firstReason', 'lastReason', 'firstVersion', 'lastVersion'}
        reasons = (WORKFLOW_REASONS - {'NONE'}) | {'UNKNOWN_EDITOR', 'LOGIN_TIMEOUT'}
        if (not isinstance(repair, dict) or set(repair) != keys or
                not isinstance(repair['id'], str) or not re.fullmatch(
                    r'[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}', repair['id']) or
                any(type(repair[k]) is not int for k in ('firstVersion', 'lastVersion')) or
                not 0 <= repair['firstVersion'] <= repair['lastVersion'] <= version or repair['lastVersion'] == 0 or
                not isinstance(repair['firstReason'], str) or repair['firstReason'] not in reasons or
                not isinstance(repair['lastReason'], str) or
                not ((repair['state'] == 'DEVICE_CONFIRMED' and repair['lastReason'] == 'NONE') or
                     (repair['state'] == 'OPEN' and repair['lastReason'] in reasons))):
            raise ValueError('Invalid workflow repair evidence')
    if 'workflow' in value:
        validate_workflow(value['workflow'],now)
    if 'pinProbe' in value:
        validate_pin_probe(value['pinProbe'], now)
    if 'detailTransfer' in value:
        validate_detail_transfer(value['detailTransfer'],now)
    if 'degiroRam' in value:
        validate_degiro_ram(value['degiroRam'],now)
    if 'nativeResearch' in value:
        validate_native_research(value['nativeResearch'],at)
    return dict(value)

WORKFLOW_REPORT_FIELDS = {'schemaVersion','reportId','appVersionCode','finishedAtMs','outcome','failureCode',
    'clickAttempts','clicksAccepted','clicksRejected','confirmed','total'}
WORKFLOW_REPORT_FAILURES = {'NONE','APP_CHANGED','PROTECTED_VIEW','CONNECTION_ERROR','TIMEOUT','AMBIGUOUS_TARGET',
    'ACTION_REJECTED','NO_LOCAL_PLAN','AI_UNCONFIRMED','SCREEN_UNSTABLE','USER_STOP','OTHER'}
WORKFLOW_REPORT_CAPACITY = 32

def validate_workflow_report(value, now=None):
    now = now or datetime.now(timezone.utc)
    if not isinstance(value,dict) or set(value)!=WORKFLOW_REPORT_FIELDS:
        raise ValueError('Invalid technical report fields')
    if type(value['schemaVersion']) is not int or value['schemaVersion']!=1:
        raise ValueError('Invalid report schema')
    if not isinstance(value['reportId'],str) or not re.fullmatch('[a-f0-9]{32}',value['reportId']):
        raise ValueError('Invalid report ID')
    if type(value['appVersionCode']) is not int or not 1<=value['appVersionCode']<=2100000000:
        raise ValueError('Invalid report version')
    if type(value['finishedAtMs']) is not int or not 1577836800000<=value['finishedAtMs']<=int(now.timestamp()*1000)+60000:
        raise ValueError('Invalid report time')
    if (not isinstance(value['outcome'],str) or value['outcome'] not in ('VERIFIED','STOPPED') or
        not isinstance(value['failureCode'],str) or value['failureCode'] not in WORKFLOW_REPORT_FAILURES or
        ((value['outcome']=='VERIFIED') != (value['failureCode']=='NONE'))):
        raise ValueError('Invalid report outcome')
    for key in ('clickAttempts','clicksAccepted','clicksRejected','confirmed','total'):
        if value[key] is not None and (type(value[key]) is not int or not 0<=value[key]<=100000):
            raise ValueError('Invalid report measurement')
    attempts, accepted, rejected, confirmed, total = (value[k] for k in
        ('clickAttempts','clicksAccepted','clicksRejected','confirmed','total'))
    if attempts is not None and ((accepted is not None and accepted>attempts) or
        (rejected is not None and rejected>attempts) or
        (accepted is not None and rejected is not None and accepted+rejected>attempts)):
        raise ValueError('Inconsistent click counts')
    if confirmed is not None and total is not None and confirmed>total:
        raise ValueError('Inconsistent step counts')
    if value['outcome']=='VERIFIED' and (total is None or total<=0 or confirmed!=total):
        raise ValueError('Unconfirmed workflow success')
    return dict(value)

def token_hash(token):
    if not isinstance(token,str) or not re.fullmatch('[a-f0-9]{64}',token):raise PermissionError('Invalid device credential')
    return hashlib.sha256(token.encode()).hexdigest()

def _retire_cloud(conn, predicate):
    # Queue cleanup transactionally with revocation, including during provider outages.
    rows = conn.execute('SELECT token_hash,created_at FROM bob_android_diagnostic_devices WHERE '+predicate+' FOR UPDATE').fetchall()
    for digest, created in rows:
        conn.execute('INSERT INTO bob_handset_cleanup(scope) VALUES(%s) ON CONFLICT DO NOTHING',
                     (handset_cloud.scope(digest,created),))


def _cloud_status(conn, rows):
    result = []
    now = datetime.now(timezone.utc)
    for digest, revoked, expires, received, report, flows, created in rows:
        if not revoked and (expires is None or expires > now):
            data = handset_cloud.exchange('status',scope=handset_cloud.scope(digest,created))
            snap = data['snapshot']
            if snap:
                remote = json.loads(snap['payload'])
                if not report or timestamp(remote['observedAt']) >= timestamp(report['observedAt']):
                    report, received = remote, timestamp(snap['received'])
            by_id = {f['reportId']:f for f in flows}
            for flow in data['workflows']:
                by_id[flow['reportId']] = flow
            flows = list(by_id.values())[-WORKFLOW_REPORT_CAPACITY:]
        result.append((digest,revoked,expires,received,report,flows))
    return result


def init(conn):
    conn.execute('''CREATE TABLE IF NOT EXISTS bob_android_diagnostic_devices (
        token_hash TEXT PRIMARY KEY, created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        expires_at TIMESTAMPTZ NOT NULL DEFAULT now()+interval '90 days',
        revoked BOOLEAN NOT NULL DEFAULT false, received_at TIMESTAMPTZ, payload JSONB)''')
    conn.execute("CREATE TABLE IF NOT EXISTS bob_handset_cleanup(scope text PRIMARY KEY)")
    # Even ADD COLUMN IF NOT EXISTS takes ACCESS EXCLUSIVE on an existing table.
    conn.execute("""DO $migration$
        BEGIN
            IF NOT EXISTS (
                SELECT 1 FROM pg_catalog.pg_attribute
                WHERE attrelid = 'bob_android_diagnostic_devices'::regclass
                  AND attname = 'workflow_reports' AND NOT attisdropped
            ) THEN
                ALTER TABLE bob_android_diagnostic_devices ADD COLUMN IF NOT EXISTS
                    workflow_reports JSONB NOT NULL DEFAULT '[]'::jsonb;
            END IF;
        END $migration$""")

def handle(conn, payload):
    if not isinstance(payload,dict):raise ValueError('Invalid request')
    action=payload.get('action')
    if action=='register':
        digest=payload.get('tokenHash')
        permanent = payload.get('untilRevoked', False)
        if type(permanent) is not bool or set(payload)-{'action','tokenHash','untilRevoked'} or not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest):raise ValueError('Invalid pairing')
        # Bounded registrations; explicit re-registration never un-revokes a key.
        conn.execute('LOCK TABLE bob_android_diagnostic_devices IN EXCLUSIVE MODE')
        if conn.execute('SELECT revoked FROM bob_android_diagnostic_devices WHERE token_hash=%s',(digest,)).fetchone() == (True,):
            raise PermissionError('Revoked pairing')
        if handset_cloud.enabled():
            _retire_cloud(conn, 'revoked OR expires_at<now()')
        conn.execute("DELETE FROM bob_android_diagnostic_devices WHERE revoked OR expires_at<now()")
        prior=conn.execute('SELECT isfinite(expires_at) FROM bob_android_diagnostic_devices WHERE token_hash=%s',(digest,)).fetchone()
        if prior is None:
            if conn.execute('SELECT count(*) FROM bob_android_diagnostic_devices').fetchone()[0]>=20:raise ValueError('Pairing limit')
            conn.execute('INSERT INTO bob_android_diagnostic_devices(token_hash) VALUES(%s)',(digest,))
        if permanent:
            conn.execute("UPDATE bob_android_diagnostic_devices SET expires_at='infinity' WHERE token_hash=%s AND NOT revoked",(digest,))
        return {'ok':True,'paired':True,'expiresDays':None if permanent or prior == (False,) else 90}
    if action=='revokeAll':
        if set(payload)!={'action'}:raise ValueError('Invalid revoke')
        if handset_cloud.enabled():
            _retire_cloud(conn, 'NOT revoked')
        conn.execute("UPDATE bob_android_diagnostic_devices SET revoked=true,payload=NULL,workflow_reports='[]'::jsonb")
        return {'ok':True,'revoked':True}
    if action!='report' or set(payload)!={'action','token','report'}:raise ValueError('Invalid operation')
    digest=token_hash(payload['token'])
    # Validate authentication before parsing any report. Device tokens cannot register/read.
    cloud = handset_cloud.enabled()
    columns = 'created_at' if cloud else 'token_hash,workflow_reports'
    device=conn.execute('SELECT '+columns+' FROM bob_android_diagnostic_devices WHERE token_hash=%s AND NOT revoked AND expires_at>now() FOR UPDATE', (digest,)).fetchone()
    if not device:raise PermissionError('Device not paired or revoked')
    # A dedicated technical result is independent of the latest status snapshot.
    # The authenticated device row is locked above, so duplicate IDs and receipts
    # are atomic even when the client retries or different jobs race.
    raw=payload['report']
    if isinstance(raw,dict) and set(raw)=={'workflowReport'}:
        report=validate_workflow_report(raw['workflowReport'])
        if cloud:
            # Check legacy report IDs only for workflow uploads, never for heartbeats.
            old = conn.execute('SELECT workflow_reports FROM bob_android_diagnostic_devices WHERE token_hash=%s',(digest,)).fetchone()[0]
            prior = next((item for item in old if item['reportId']==report['reportId']),None)
            if prior is not None and prior != report:
                raise ValueError('Conflicting technical report ID')
            if prior is None and not handset_cloud.exchange('workflow',scope=handset_cloud.scope(digest,device[0]),
                    reportId=report['reportId'],payload=handset_cloud.encode(report)):
                raise ValueError('Conflicting technical report ID')
            return {'ok':True,'saved':True,'reportId':report['reportId']}
        retained=device[1]
        if not isinstance(retained,list) or len(retained)>WORKFLOW_REPORT_CAPACITY:
            raise ValueError('Invalid stored technical reports')
        existing=next((item for item in retained if item['reportId']==report['reportId']),None)
        if existing is not None:
            if existing!=report:raise ValueError('Conflicting technical report ID')
        else:
            retained=(retained+[report])[-WORKFLOW_REPORT_CAPACITY:]
            saved=conn.execute('UPDATE bob_android_diagnostic_devices SET workflow_reports=%s::jsonb WHERE token_hash=%s AND NOT revoked AND expires_at>now()',
                               (json.dumps(retained),digest))
            if saved.rowcount!=1:raise PermissionError('Device no longer paired')
        return {'ok':True,'saved':True,'reportId':report['reportId']}
    report=validate_report(raw)
    # Keep the latest observation; delayed retries cannot replace newer snapshots.
    if cloud:
        accepted = handset_cloud.exchange('snapshot',scope=handset_cloud.scope(digest,device[0]),
                       observed=int(timestamp(report['observedAt']).timestamp()*1000000),
                       payload=handset_cloud.encode(report))
    else:
        updated=conn.execute('''UPDATE bob_android_diagnostic_devices SET payload=%s::jsonb,received_at=now()
            WHERE token_hash=%s AND NOT revoked AND expires_at>now()
            AND (payload IS NULL OR (payload->>'observedAt')::timestamptz<=%s::timestamptz)''',
            (json.dumps(report),digest,report['observedAt']))
        accepted = bool(updated.rowcount)
    workflow = report.get('workflow') or {}
    if (accepted and workflow.get('state') == 'STOPPED' and
            workflow.get('reason') in {'TIMEOUT', 'AMBIGUOUS_TARGET', 'ACTION_REJECTED',
                                       'SERVICE_INTERRUPTED', 'SCREEN_UNSTABLE', 'CONNECTION_ERROR'}):
        # A phone may re-send the same workflow event in subsequent reports.
        # The private store deduplicates retries in the same database transaction.
        import bob_repair_store
        event_key = '|'.join(('workflow', digest, workflow['at'], workflow['reason']))
        bob_repair_store.handle(conn, 'write', {
            'id': hashlib.sha256(event_key.encode()).hexdigest()[:32],
            'kind': 'detected', 'code': 'handset-workflow-failed', 'at': workflow['at'],
        })
    return {'ok':True,'saved':True,'reportId':report['reportId'],
            'diagnosticCapabilities':{PIN_INTERRUPTION_CAPABILITY:True}}

def status(conn):
    if handset_cloud.enabled():
        rows = conn.execute("SELECT token_hash,revoked,CASE WHEN isfinite(expires_at) THEN expires_at END,received_at,payload,workflow_reports,created_at FROM bob_android_diagnostic_devices ORDER BY created_at DESC LIMIT 20").fetchall()
        rows = _cloud_status(conn,rows)
    else:
        rows=conn.execute('''SELECT token_hash,revoked,CASE WHEN isfinite(expires_at) THEN expires_at END,received_at,payload,workflow_reports
        FROM bob_android_diagnostic_devices ORDER BY created_at DESC LIMIT 20''').fetchall()
    now=datetime.now(timezone.utc)
    return {'status':'observed' if rows else 'not-paired','readOnly':True,'remoteControl':False,
        'listImports':__import__('android_list').status(conn),
        'devices':[{'deviceId':r[0][:12],'revoked':r[1],'expiresAt':r[2].isoformat() if r[2] else None,
          'receivedAt':r[3].isoformat() if r[3] else None,
          'fresh':bool(not r[1] and (r[2] is None or r[2]>now) and r[3] and (now-r[3]).total_seconds()<1800 and r[4] and -60<=(now-timestamp(r[4]['observedAt'])).total_seconds()<1800),
          'report':r[4], 'technicalWorkflowReportCount':len(r[5]) if not r[1] and (r[2] is None or r[2]>now) else 0,
          'technicalWorkflowReport':r[5][-1] if not r[1] and (r[2] is None or r[2]>now) and r[5] else None} for r in rows]}
