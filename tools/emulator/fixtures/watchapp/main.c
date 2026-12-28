// The watch side of the test watchapps. It shows what the phone sent last, answers it, and
// starts a dictation when the phone asks for one.
#include <pebble.h>

enum { KEY_PING = 0, KEY_PONG = 1, KEY_DICTATE = 2, KEY_HEARD = 3, KEY_STATUS = 4 };

static Window *s_window;
static TextLayer *s_text;
static char s_buffer[128];
static DictationSession *s_dictation;

static void show(const char *text) {
  strncpy(s_buffer, text, sizeof(s_buffer) - 1);
  text_layer_set_text(s_text, s_buffer);
}

static void heard(DictationSession *session, DictationSessionStatus status, char *text, void *context) {
  DictionaryIterator *out;
  show(text ? text : "nothing heard");
  if (app_message_outbox_begin(&out) == APP_MSG_OK) {
    dict_write_int32(out, KEY_STATUS, status);
    dict_write_cstring(out, KEY_HEARD, text ? text : "");
    app_message_outbox_send();
  }
}

static void dictate(void) {
  if (!s_dictation) {
    s_dictation = dictation_session_create(256, heard, NULL);
    dictation_session_enable_confirmation(s_dictation, false);
    dictation_session_enable_error_dialogs(s_dictation, false);
  }
  dictation_session_start(s_dictation);
}

static void received(DictionaryIterator *in, void *context) {
  Tuple *ping = dict_find(in, KEY_PING);
  if (dict_find(in, KEY_DICTATE)) {
    dictate();
    return;
  }
  if (ping) {
    DictionaryIterator *out;
    show(ping->value->cstring);
    if (app_message_outbox_begin(&out) == APP_MSG_OK) {
      dict_write_cstring(out, KEY_PONG, ping->value->cstring);
      app_message_outbox_send();
    }
  }
}

static void select_click(ClickRecognizerRef recognizer, void *context) { dictate(); }

static void clicks(void *context) { window_single_click_subscribe(BUTTON_ID_SELECT, select_click); }

int main(void) {
  s_window = window_create();
  window_set_click_config_provider(s_window, clicks);
  window_stack_push(s_window, false);
  Layer *root = window_get_root_layer(s_window);
  s_text = text_layer_create(layer_get_bounds(root));
  layer_add_child(root, text_layer_get_layer(s_text));
  show(APP_TITLE);
  app_message_register_inbox_received(received);
  app_message_open(512, 512);
  app_event_loop();
  if (s_dictation) dictation_session_destroy(s_dictation);
  text_layer_destroy(s_text);
  window_destroy(s_window);
}
