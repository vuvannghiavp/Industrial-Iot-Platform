
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <inttypes.h>
#include <time.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_system.h"
#include "esp_log.h"
#include "sdkconfig.h"
#include "my_mqtt.h"
#include "confi.h"
#include "cJSON.h"
#include "esp_err.h"

extern char esp_ip[16];
extern bool wifi_connected;

esp_mqtt_client_handle_t client = NULL;
static const char *TAG = "MQTT";
static char *s_mqtt_payload_buf = NULL;
static size_t s_mqtt_payload_expected_len = 0;
static char s_mqtt_topic_buf[256] = {0};

static bool valid_topic_id(const char *id)
{
    if (id == NULL || id[0] == '\0')
    {
        return false;
    }
    for (const char *cursor = id; *cursor != '\0'; cursor++)
    {
        if (!((*cursor >= 'a' && *cursor <= 'z') ||
              (*cursor >= '0' && *cursor <= '9') || *cursor == '-'))
        {
            return false;
        }
    }
    return true;
}

static bool make_home_topic(char *topic, size_t topic_size, const char *suffix)
{
    if (!valid_topic_id(CONFIG_HOME_USER_ID) ||
        !valid_topic_id(CONFIG_HOME_ROOM_ID) ||
        !valid_topic_id(CONFIG_HOME_DEVICE_ID) ||
        suffix == NULL || suffix[0] == '\0')
    {
        ESP_LOGE(TAG, "Invalid home MQTT topic identity or suffix");
        return false;
    }
    for (const char *cursor = suffix; *cursor != '\0'; cursor++)
    {
        if (*cursor == '/')
        {
            if (cursor == suffix || cursor[1] == '\0' || cursor[1] == '/')
            {
                ESP_LOGE(TAG, "Invalid home MQTT topic suffix");
                return false;
            }
        }
        else if (!( (*cursor >= 'a' && *cursor <= 'z') ||
                    (*cursor >= '0' && *cursor <= '9') || *cursor == '-' ||
                    (strcmp(suffix, "command/#") == 0 && *cursor == '#')))
        {
            ESP_LOGE(TAG, "Invalid home MQTT topic suffix");
            return false;
        }
    }
    int length = snprintf(topic, topic_size, "home/v1/%s/%s/%s/%s",
                          CONFIG_HOME_USER_ID, CONFIG_HOME_ROOM_ID,
                          CONFIG_HOME_DEVICE_ID, suffix);
    if (length < 0 || (size_t)length >= topic_size)
    {
        ESP_LOGE(TAG, "Home MQTT topic exceeds buffer capacity");
        return false;
    }
    return true;
}

static bool is_home_topic(const char *topic, const char *suffix)
{
    char expected_topic[256];
    return make_home_topic(expected_topic, sizeof(expected_topic), suffix) &&
           strcmp(topic, expected_topic) == 0;
}

static int publish_home_topic(esp_mqtt_client_handle_t mqtt_client,
                              const char *suffix,
                              const char *payload,
                              int qos,
                              int retain)
{
    char topic[256];
    if (!make_home_topic(topic, sizeof(topic), suffix))
    {
        return -1;
    }
    return esp_mqtt_client_publish(mqtt_client, topic, payload, 0, qos, retain);
}

static void add_reading_timestamp(cJSON *reading)
{
    time_t now = time(NULL);
    struct tm utc_time = {0};
    char timestamp[25];
    if (now < 1577836800 || gmtime_r(&now, &utc_time) == NULL ||
        strftime(timestamp, sizeof(timestamp), "%Y-%m-%dT%H:%M:%SZ", &utc_time) == 0)
    {
        ESP_LOGW(TAG, "Sensor reading timestamp unavailable; SNTP may not be synchronized");
        return;
    }
    cJSON_AddStringToObject(reading, "timestamp", timestamp);
}

#define COMMAND_ID_HEX_LENGTH 32U

static bool extract_command_id(const cJSON *root, char command_id[COMMAND_ID_HEX_LENGTH + 1U])
{
    cJSON *command_id_item = cJSON_GetObjectItem(root, "command_id");
    if (!cJSON_IsString(command_id_item) || command_id_item->valuestring == NULL)
    {
        command_id[0] = '\0';
        return false;
    }

    const char *value = command_id_item->valuestring;
    if (strlen(value) != COMMAND_ID_HEX_LENGTH)
    {
        ESP_LOGW(TAG, "Ignoring malformed command_id");
        command_id[0] = '\0';
        return false;
    }
    for (size_t i = 0; i < COMMAND_ID_HEX_LENGTH; i++)
    {
        if (!((value[i] >= '0' && value[i] <= '9') ||
              (value[i] >= 'a' && value[i] <= 'f')))
        {
            ESP_LOGW(TAG, "Ignoring non-hex command_id");
            command_id[0] = '\0';
            return false;
        }
    }
    memcpy(command_id, value, COMMAND_ID_HEX_LENGTH + 1U);
    return true;
}

static void add_command_result(cJSON *response,
                               const char *command_id,
                               const char *status,
                               const char *error)
{
    if (command_id == NULL || command_id[0] == '\0')
    {
        return;
    }
    cJSON_AddStringToObject(response, "command_id", command_id);
    cJSON_AddStringToObject(response, "command_status", status);
    if (error != NULL && error[0] != '\0')
    {
        cJSON_AddStringToObject(response, "command_error", error);
    }
}

static void publish_switch_command_result(const char *topic_suffix,
                                          const char *device,
                                          bool actual_state,
                                          const char *command_id,
                                          const char *status,
                                          const char *error)
{
    cJSON *response = cJSON_CreateObject();
    if (response == NULL)
    {
        ESP_LOGE(TAG, "Could not allocate command ACK JSON");
        return;
    }
    cJSON_AddStringToObject(response, "device", device);
    cJSON_AddStringToObject(response, "state", actual_state ? "ON" : "OFF");
    cJSON_AddBoolToObject(response, "value", actual_state);
    cJSON_AddStringToObject(response, "unit", "bool");
    cJSON_AddStringToObject(response, "quality", "good");
    add_command_result(response, command_id, status, error);
    add_reading_timestamp(response);

    char *payload = cJSON_PrintUnformatted(response);
    if (payload != NULL)
    {
        publish_home_topic(client, topic_suffix, payload, 1, 1);
        cJSON_free(payload);
    }
    cJSON_Delete(response);
}

static void apply_fan_state(bool fan_on);
void mqtt_data_dispatch(const char *topic, int topic_len,
                        const char *data, int data_len);
static bool parse_on_off_state(const cJSON *state_item, bool *state)
{
    if (state_item == NULL || state == NULL)
    {
        return false;
    }

    if (cJSON_IsBool(state_item))
    {
        *state = cJSON_IsTrue(state_item);
        return true;
    }

    if (cJSON_IsNumber(state_item))
    {
        *state = state_item->valueint != 0;
        return true;
    }

    if (cJSON_IsString(state_item) && state_item->valuestring != NULL)
    {
        const char *value = state_item->valuestring;
        if (strcmp(value, "ON") == 0 || strcmp(value, "on") == 0 ||
            strcmp(value, "true") == 0 || strcmp(value, "TRUE") == 0 ||
            strcmp(value, "1") == 0)
        {
            *state = true;
            return true;
        }
        if (strcmp(value, "OFF") == 0 || strcmp(value, "off") == 0 ||
            strcmp(value, "false") == 0 || strcmp(value, "FALSE") == 0 ||
            strcmp(value, "0") == 0)
        {
            *state = false;
            return true;
        }
    }

    return false;
}

static bool parse_command_state(const cJSON *root, bool *state)
{
    cJSON *state_item = cJSON_GetObjectItem(root, "state");
    if (state_item != NULL)
    {
        return parse_on_off_state(state_item, state);
    }

    cJSON *action_item = cJSON_GetObjectItem(root, "action");
    if (cJSON_IsString(action_item) && action_item->valuestring != NULL)
    {
        if (strcmp(action_item->valuestring, "turn_on") == 0)
        {
            *state = true;
            return true;
        }
        if (strcmp(action_item->valuestring, "turn_off") == 0)
        {
            *state = false;
            return true;
        }
    }
    return false;
}

static void handle_complete_mqtt_message(const char *topic, const char *payload, size_t payload_len)
{
    cJSON *root = cJSON_ParseWithLength(payload, payload_len);
    if (root == NULL)
    {
        ESP_LOGW(TAG, "MQTT_EVENT_DATA payload parse failed");
        return;
    }

    char command_id[COMMAND_ID_HEX_LENGTH + 1U] = {0};
    extract_command_id(root, command_id);

    if (is_home_topic(topic, "command/led"))
    {
        bool led_on;
        if (!parse_command_state(root, &led_on))
        {
            ESP_LOGW(TAG, "Ignoring invalid LED command payload");
            publish_switch_command_result(
                "state/led", "led", s_equipment_status.led_state,
                command_id, "failed", "invalid_led_command");
            cJSON_Delete(root);
            return;
        }
        gpio_set_level(RELAY1_GPIO, led_on ? 1 : 0);
        s_equipment_status.led_state = led_on;
        ESP_LOGI(TAG, "[LED SET] state=%s", led_on ? "ON" : "OFF");
        publish_switch_command_result(
            "state/led", "led", s_equipment_status.led_state,
            command_id, "confirmed", NULL);
    }
    else if (is_home_topic(topic, "command/fan"))
    {
        bool fan_on;
        if (!parse_command_state(root, &fan_on))
        {
            ESP_LOGW(TAG, "Ignoring invalid fan command payload");
            publish_switch_command_result(
                "state/fan", "fan", s_equipment_status.fan_state,
                command_id, "failed", "invalid_fan_command");
            cJSON_Delete(root);
            return;
        }
        apply_fan_state(fan_on);
        ESP_LOGI(TAG, "[FAN SET] state=%s", fan_on ? "ON" : "OFF");
        publish_switch_command_result(
            "state/fan", "fan", s_equipment_status.fan_state,
            command_id, "confirmed", NULL);
    }
    else
    {
        mqtt_data_dispatch(topic, (int)strlen(topic), payload, (int)payload_len);
    }

    cJSON_Delete(root);
}

static void publish_fan_status(bool fan_on)
{
    cJSON *root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "device", "fan");
    cJSON_AddStringToObject(root, "state", fan_on ? "ON" : "OFF");
    char *payload = cJSON_PrintUnformatted(root);
    publish_home_topic(client, "state/fan", payload, 1, 1);
    cJSON_Delete(root);
    free(payload);
}

static void apply_fan_state(bool fan_on)
{
    gpio_set_level(RELAY2_GPIO, fan_on ? 1 : 0);
    s_equipment_status.fan_state = fan_on;
}

static void publish_led_mode_command_result(const char *command_id,
                                            const char *status,
                                            const char *error)
{
    cJSON *response = cJSON_CreateObject();
    if (response == NULL)
    {
        ESP_LOGE(TAG, "Could not allocate LED mode ACK JSON");
        return;
    }
    cJSON_AddStringToObject(
        response, "mode", s_equipment_status.led_auto_mode ? "auto" : "manual");
    cJSON_AddBoolToObject(response, "auto_mode", s_equipment_status.led_auto_mode);
    cJSON_AddBoolToObject(response, "value", s_equipment_status.led_state);
    cJSON_AddBoolToObject(response, "success", strcmp(status, "confirmed") == 0);
    add_command_result(response, command_id, status, error);
    add_reading_timestamp(response);

    char *payload = cJSON_PrintUnformatted(response);
    if (payload != NULL)
    {
        publish_home_topic(client, "state/led/mode", payload, 1, 1);
        cJSON_free(payload);
    }
    cJSON_Delete(response);
}

// ================================================================
// Xử lý chuyển đổi chế độ LED (Auto/Manual)
// ================================================================
static void handle_led_mode_switch(const char *data, int data_len)
{
    cJSON *root = cJSON_ParseWithLength(data, data_len);
    if (root == NULL)
    {
        ESP_LOGE(TAG, "[LED MODE] Lỗi parse JSON");
        return;
    }

    char command_id[COMMAND_ID_HEX_LENGTH + 1U] = {0};
    extract_command_id(root, command_id);

    cJSON *mode_item = cJSON_GetObjectItem(root, "mode");
    if (!cJSON_IsString(mode_item) || mode_item->valuestring == NULL ||
        (strcmp(mode_item->valuestring, "auto") != 0 &&
         strcmp(mode_item->valuestring, "manual") != 0))
    {
        ESP_LOGW(TAG, "[LED MODE] Invalid mode; expected auto/manual");
        publish_led_mode_command_result(command_id, "failed", "invalid_light_mode");
        cJSON_Delete(root);
        return;
    }

    const char *mode_str = mode_item->valuestring;
    bool auto_mode = (strcmp(mode_str, "auto") == 0);

    s_equipment_status.led_auto_mode = auto_mode;
    ESP_LOGI(TAG, "[LED MODE] Chuyển sang: %s", auto_mode ? "AUTO" : "MANUAL");

    publish_led_mode_command_result(command_id, "confirmed", NULL);

    cJSON_Delete(root);
}

// ================================================================
// Xử lý bật/tắt đèn MANUAL
// ================================================================
static void handle_led_manual_control(const char *data, int data_len)
{
    cJSON *root = cJSON_ParseWithLength(data, data_len);
    if (root == NULL)
    {
        ESP_LOGE(TAG, "[LED MANUAL] Lỗi parse JSON");
        return;
    }

    char command_id[COMMAND_ID_HEX_LENGTH + 1U] = {0};
    extract_command_id(root, command_id);

    cJSON *state_item = cJSON_GetObjectItem(root, "state");
    bool led_on = false;
    if (!parse_on_off_state(state_item, &led_on))
    {
        ESP_LOGW(TAG, "[LED MANUAL] Invalid state");
        publish_switch_command_result(
            "state/led/control", "led", s_equipment_status.led_state,
            command_id, "failed", "invalid_light_state");
        cJSON_Delete(root);
        return;
    }

    // Chỉ điều khiển thủ công khi ở chế độ MANUAL
    if (!s_equipment_status.led_auto_mode)
    {
        gpio_set_level(RELAY1_GPIO, led_on ? 1 : 0);
        s_equipment_status.led_state = led_on;
        ESP_LOGI(TAG, "[LED MANUAL] Đèn: %s", led_on ? "BẬT" : "TẮT");
    }
    else
    {
        ESP_LOGW(TAG, "[LED MANUAL] Ở chế độ AUTO, không thể điều khiển thủ công");
    }

    publish_switch_command_result(
        "state/led/control", "led", s_equipment_status.led_state,
        command_id,
        s_equipment_status.led_auto_mode ? "failed" : "confirmed",
        s_equipment_status.led_auto_mode ? "light_is_in_auto_mode" : NULL);

    cJSON_Delete(root);
}

void mqtt_data_dispatch(const char *topic, int topic_len,
                        const char *data, int data_len)
{
    (void)topic_len;
    if (is_home_topic(topic, "command/led/mode"))
    {
        handle_led_mode_switch(data, data_len);
    }
    else if (is_home_topic(topic, "command/led/control"))
    {
        handle_led_manual_control(data, data_len);
    }
}
// static void log_error_if_nonzero(const char *message, int error_code)
// {
//     if (error_code != 0)
//     {
//         ESP_LOGE(TAG, "Last error %s: 0x%x", message, error_code);
//     }
// }
// 2. GỬI DỮ LIỆU CẢM BIẾN LÊN WEB DASHBOARD:
void publish_dht22_data(esp_mqtt_client_handle_t client, float temp, float humidity)
{
    char suffix[128];
    cJSON *temperature = cJSON_CreateObject();
    cJSON_AddNumberToObject(temperature, "value", temp);
    cJSON_AddStringToObject(temperature, "unit", "Cel");
    cJSON_AddStringToObject(temperature, "quality", "good");
    add_reading_timestamp(temperature);
    char *temperature_payload = cJSON_PrintUnformatted(temperature);
    snprintf(suffix, sizeof(suffix), "telemetry/%s/temperature",
             CONFIG_HOME_TEMPERATURE_SENSOR_ID);
    publish_home_topic(client, suffix, temperature_payload, 0, 0);
    cJSON_Delete(temperature);
    free(temperature_payload);

    cJSON *humidity_json = cJSON_CreateObject();
    cJSON_AddNumberToObject(humidity_json, "value", humidity);
    cJSON_AddStringToObject(humidity_json, "unit", "%");
    cJSON_AddStringToObject(humidity_json, "quality", "good");
    add_reading_timestamp(humidity_json);
    char *humidity_payload = cJSON_PrintUnformatted(humidity_json);
    snprintf(suffix, sizeof(suffix), "telemetry/%s/humidity",
             CONFIG_HOME_HUMIDITY_SENSOR_ID);
    publish_home_topic(client, suffix, humidity_payload, 0, 0);
    cJSON_Delete(humidity_json);
    free(humidity_payload);
}
void publish_lux_data(esp_mqtt_client_handle_t client, float lux)
{
    cJSON *root = cJSON_CreateObject();
    cJSON_AddNumberToObject(root, "value", lux);
    cJSON_AddStringToObject(root, "unit", "lx");
    cJSON_AddStringToObject(root, "quality", "good");
    add_reading_timestamp(root);

    char *payload = cJSON_PrintUnformatted(root);
    char suffix[128];
    snprintf(suffix, sizeof(suffix), "telemetry/%s/illuminance",
             CONFIG_HOME_ILLUMINANCE_SENSOR_ID);
    publish_home_topic(client, suffix, payload, 0, 0);

    cJSON_Delete(root);
    free(payload);
}
void publish_motion_data(esp_mqtt_client_handle_t client, uint8_t motion_detected)
{
    cJSON *root = cJSON_CreateObject();
    cJSON_AddBoolToObject(root, "value", motion_detected != 0);
    cJSON_AddStringToObject(root, "unit", "bool");
    cJSON_AddStringToObject(root, "quality", "good");
    add_reading_timestamp(root);

    char *payload = cJSON_PrintUnformatted(root);
    char suffix[128];
    snprintf(suffix, sizeof(suffix), "telemetry/%s/occupancy",
             CONFIG_HOME_MOTION_SENSOR_ID);
    publish_home_topic(client, suffix, payload, 0, 0);

    cJSON_Delete(root);
    free(payload);
}
// void publish_status(esp_mqtt_client_handle_t client)
// {
//     cJSON *root = cJSON_CreateObject();
//     cJSON_AddStringToObject(root, "status", "online");
//     cJSON_AddStringToObject(root, "ip", esp_ip);
//     char *payload = cJSON_PrintUnformatted(root); // convert JSON into 1 string
//     publish_home_topic(client, "availability", payload, 1, 1);
//     // qos = 1, retain = 1
//     cJSON_Delete(root);
//     free(payload);
// }
void publish_feedback(esp_mqtt_client_handle_t client, const char *device, const char *state)
{
    bool device_on = strcmp(state, "ON") == 0;
    cJSON *root = cJSON_CreateObject();
    cJSON_AddStringToObject(root, "device", device);
    cJSON_AddStringToObject(root, "state", state);
    cJSON_AddBoolToObject(root, "value", device_on);
    cJSON_AddStringToObject(root, "unit", "bool");
    cJSON_AddStringToObject(root, "quality", "good");
    add_reading_timestamp(root);

    char *payload = cJSON_PrintUnformatted(root); // convert JSON into 1 string
    char suffix[48];
    snprintf(suffix, sizeof(suffix), "state/%s", device);
    publish_home_topic(client, suffix, payload, 1, 1);

    cJSON_Delete(root);
    free(payload);
}

void publish_led_status(esp_mqtt_client_handle_t mqtt_client, const char *payload)
{
    publish_home_topic(mqtt_client, "state/led", payload, 1, 1);
}

void publish_status(void)
{
    if (client == NULL)
    {
        return;
    }
    cJSON *status = cJSON_CreateObject();
    cJSON_AddStringToObject(status, "status", "online");
    cJSON_AddStringToObject(status, "ip", esp_ip);
    char *payload = cJSON_PrintUnformatted(status);
    publish_home_topic(client, "availability", payload, 1, 1);
    cJSON_free(payload);
    cJSON_Delete(status);
}

static bool is_valid_owner_id(const char *owner_id)
{
    if (owner_id == NULL || owner_id[0] < '1' || owner_id[0] > '9')
    {
        return false;
    }
    for (const char *character = owner_id + 1; *character != '\0'; character++)
    {
        if (*character < '0' || *character > '9')
        {
            return false;
        }
    }
    return true;
}

void mqtt_app_start(void)
{
    static char availability_topic[256];
    if (!is_valid_owner_id(CONFIG_HOME_USER_ID))
    {
        ESP_LOGE(TAG, "HOME_USER_ID must be a positive numeric backend user ID");
        return;
    }
    if (!valid_topic_id(CONFIG_HOME_ROOM_ID) ||
        !valid_topic_id(CONFIG_HOME_DEVICE_ID))
    {
        ESP_LOGE(TAG, "HOME_ROOM_ID and HOME_DEVICE_ID must be valid topic segments");
        return;
    }
    if (strncmp(CONFIG_HOME_MQTT_BROKER_URI, "mqtt://", 7) != 0)
    {
        ESP_LOGE(TAG, "Local Pi broker must use mqtt:// without TLS certificates");
        return;
    }
    if (CONFIG_HOME_MQTT_PASSWORD[0] == '\0')
    {
        ESP_LOGE(TAG, "HOME_MQTT_PASSWORD must be configured in menuconfig");
        return;
    }
    if (!make_home_topic(availability_topic, sizeof(availability_topic), "availability"))
    {
        return;
    }
    esp_mqtt_client_config_t mqtt_cfg = {
        .broker.address.uri = CONFIG_HOME_MQTT_BROKER_URI,
        .credentials.username = CONFIG_HOME_USER_ID,
        .credentials.authentication.password = CONFIG_HOME_MQTT_PASSWORD,
        .session.keepalive = 30,
        .session.last_will = {
            .topic = availability_topic,
            .msg = "{\"status\":\"offline\"}",
            .msg_len = 20,
            .qos = 1,
            .retain = 1,
        },
    };
    client = esp_mqtt_client_init(&mqtt_cfg);
    esp_mqtt_client_register_event(client, ESP_EVENT_ANY_ID, mqtt_event_handler, NULL);
    esp_mqtt_client_start(client);
}

void mqtt_event_handler(void *handler_args, esp_event_base_t base, int32_t event_id, void *event_data)
{
    ESP_LOGD(TAG, "Event dispatched from event loop base=%s, event_id=%" PRIi32 "", base, event_id);
    esp_mqtt_event_handle_t event = event_data;
    esp_mqtt_client_handle_t client = event->client;
    switch ((esp_mqtt_event_id_t)event_id)
    {
        // ESP32 kết nối MQTT Broker thành công. Subscribe các topic, gửi trạng thái ban đầu
    case MQTT_EVENT_CONNECTED:
        ESP_LOGI(TAG, "MQTT_EVENT_CONNECTED");
        wifi_connected = true;
        char command_topic[256];
        if (make_home_topic(command_topic, sizeof(command_topic), "command/#"))
        {
            esp_mqtt_client_subscribe(client, command_topic, 1);
        }
        publish_status();
        publish_fan_status(s_equipment_status.fan_state);
        break;
        // Biết MQTT đã mất kết nối, ghi log/xử lý trạng thái
    case MQTT_EVENT_DISCONNECTED:
        wifi_connected = false;
        free(s_mqtt_payload_buf);
        s_mqtt_payload_buf = NULL;
        s_mqtt_payload_expected_len = 0;
        s_mqtt_topic_buf[0] = '\0';
        ESP_LOGI(TAG, "MQTT_EVENT_DISCONNECTED");
        break;
        // Kiểm tra việc subscribe đã thành công
    case MQTT_EVENT_SUBSCRIBED:
        ESP_LOGI(TAG, "SUBSRIBED_SUCCECSSFULLY");
        break;
        // Theo dõi việc gửi message
    case MQTT_EVENT_PUBLISHED:
        ESP_LOGI(TAG, "PUBLISH_SUCCECSSFULLY");
        break;
        // ESP32 nhận được message từ topic đã subscribe. Đọc topic + payload và xử lý lệnh/dữ liệu
    case MQTT_EVENT_DATA:
    {
        ESP_LOGI(TAG, "MQTT_EVENT_DATA");
        if (event->current_data_offset == 0)
        {
            free(s_mqtt_payload_buf);
            s_mqtt_payload_buf = NULL;
            s_mqtt_payload_expected_len = (size_t)event->total_data_len;
            memset(s_mqtt_topic_buf, 0, sizeof(s_mqtt_topic_buf));
            snprintf(s_mqtt_topic_buf, sizeof(s_mqtt_topic_buf), "%.*s", event->topic_len, event->topic);
            s_mqtt_payload_buf = malloc(s_mqtt_payload_expected_len + 1);
            if (s_mqtt_payload_buf == NULL)
            {
                ESP_LOGE(TAG, "MQTT_EVENT_DATA payload malloc failed");
                break;
            }
        }
        else if (s_mqtt_payload_buf == NULL)
        {
            ESP_LOGW(TAG, "MQTT_EVENT_DATA received fragmented payload without buffer");
            break;
        }

        if (event->current_data_offset + event->data_len > s_mqtt_payload_expected_len)
        {
            ESP_LOGW(TAG, "MQTT_EVENT_DATA fragment overflow");
            free(s_mqtt_payload_buf);
            s_mqtt_payload_buf = NULL;
            s_mqtt_payload_expected_len = 0;
            break;
        }

        memcpy(s_mqtt_payload_buf + event->current_data_offset, event->data, event->data_len);

        if (event->current_data_offset + event->data_len < s_mqtt_payload_expected_len)
        {
            break;
        }

        s_mqtt_payload_buf[s_mqtt_payload_expected_len] = '\0';
        handle_complete_mqtt_message(s_mqtt_topic_buf, s_mqtt_payload_buf, s_mqtt_payload_expected_len);

        free(s_mqtt_payload_buf);
        s_mqtt_payload_buf = NULL;
        s_mqtt_payload_expected_len = 0;
        s_mqtt_topic_buf[0] = '\0';
        break;
    }
    default:
        ESP_LOGI(TAG, "Other event id:%d", event->event_id);
        break;
    }
}
