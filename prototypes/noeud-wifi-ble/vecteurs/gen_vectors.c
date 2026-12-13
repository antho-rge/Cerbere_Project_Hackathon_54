#include <stdio.h>
#include <string.h>
#include <opendroneid.h>

static void print_hex(const char *key, const uint8_t *bytes, size_t size, int is_last)
{
    printf("  \"%s\": \"", key);
    for (size_t i = 0; i < size; i++)
        printf("%02x", bytes[i]);
    printf("\"%s\n", is_last ? "" : ",");
}

static void fill_uas(ODID_UAS_Data *uas)
{
    odid_initUasData(uas);

    uas->BasicID[0].IDType = ODID_IDTYPE_SERIAL_NUMBER;
    uas->BasicID[0].UAType = ODID_UATYPE_HELICOPTER_OR_MULTIROTOR;
    strncpy(uas->BasicID[0].UASID, "1581F5FJD239C00DW22E", sizeof(uas->BasicID[0].UASID));
    uas->BasicIDValid[0] = 1;

    uas->Location.Status = ODID_STATUS_AIRBORNE;
    uas->Location.Direction = 215.7f;
    uas->Location.SpeedHorizontal = 5.4f;
    uas->Location.SpeedVertical = 5.25f;
    uas->Location.Latitude = 48.6921;
    uas->Location.Longitude = 6.1844;
    uas->Location.AltitudeBaro = 100;
    uas->Location.AltitudeGeo = 310;
    uas->Location.HeightType = ODID_HEIGHT_REF_OVER_TAKEOFF;
    uas->Location.Height = 80;
    uas->Location.HorizAccuracy = createEnumHorizontalAccuracy(2.5f);
    uas->Location.VertAccuracy = createEnumVerticalAccuracy(0.5f);
    uas->Location.BaroAccuracy = createEnumVerticalAccuracy(1.5f);
    uas->Location.SpeedAccuracy = createEnumSpeedAccuracy(0.5f);
    uas->Location.TSAccuracy = createEnumTimestampAccuracy(0.2f);
    uas->Location.TimeStamp = 360.5f;
    uas->LocationValid = 1;

    uas->SelfID.DescType = ODID_DESC_TYPE_TEXT;
    strncpy(uas->SelfID.Desc, "Essai hackathon 54", sizeof(uas->SelfID.Desc));
    uas->SelfIDValid = 1;

    uas->System.OperatorLocationType = ODID_OPERATOR_LOCATION_TYPE_LIVE_GNSS;
    uas->System.ClassificationType = ODID_CLASSIFICATION_TYPE_EU;
    uas->System.OperatorLatitude = 48.6910;
    uas->System.OperatorLongitude = 6.1830;
    uas->System.AreaCount = 1;
    uas->System.AreaRadius = 0;
    uas->System.AreaCeiling = -1000;
    uas->System.AreaFloor = -1000;
    uas->System.CategoryEU = ODID_CATEGORY_EU_OPEN;
    uas->System.ClassEU = ODID_CLASS_EU_CLASS_1;
    uas->System.OperatorAltitudeGeo = 230.5f;
    uas->System.Timestamp = 186000000;
    uas->SystemValid = 1;

    uas->OperatorID.OperatorIdType = ODID_OPERATOR_ID;
    strncpy(uas->OperatorID.OperatorId, "FRAabcdefgh12345", sizeof(uas->OperatorID.OperatorId));
    uas->OperatorIDValid = 1;
}

int main(void)
{
    ODID_UAS_Data uas;
    fill_uas(&uas);

    ODID_BasicID_encoded basic_id;
    ODID_Location_encoded location;
    ODID_SelfID_encoded self_id;
    ODID_System_encoded system;
    ODID_OperatorID_encoded operator_id;
    encodeBasicIDMessage(&basic_id, &uas.BasicID[0]);
    encodeLocationMessage(&location, &uas.Location);
    encodeSelfIDMessage(&self_id, &uas.SelfID);
    encodeSystemMessage(&system, &uas.System);
    encodeOperatorIDMessage(&operator_id, &uas.OperatorID);

    ODID_Location_data location_back;
    ODID_System_data system_back;
    decodeLocationMessage(&location_back, &location);
    decodeSystemMessage(&system_back, &system);

    uint8_t beacon[1024];
    const char mac[6] = {0x02, 0x11, 0x22, 0x33, 0x44, 0x55};
    const char ssid[] = "RID-TEST";
    int beacon_len = odid_wifi_build_message_pack_beacon_frame(&uas, mac, ssid, strlen(ssid), 100, 7, beacon, sizeof(beacon));

    uint8_t nan[1024];
    int nan_len = odid_wifi_build_message_pack_nan_action_frame(&uas, mac, 9, nan, sizeof(nan));

    uint8_t pack[ODID_MESSAGE_SIZE * ODID_PACK_MAX_MESSAGES + 3];
    int pack_len = odid_message_build_pack(&uas, pack, sizeof(pack));

    printf("{\n");
    printf("  \"source\": \"opendroneid-core-c, encodeur de reference\",\n");
    print_hex("basic_id", (uint8_t *)&basic_id, ODID_MESSAGE_SIZE, 0);
    print_hex("location", (uint8_t *)&location, ODID_MESSAGE_SIZE, 0);
    print_hex("self_id", (uint8_t *)&self_id, ODID_MESSAGE_SIZE, 0);
    print_hex("system", (uint8_t *)&system, ODID_MESSAGE_SIZE, 0);
    print_hex("operator_id", (uint8_t *)&operator_id, ODID_MESSAGE_SIZE, 0);
    print_hex("message_pack", pack, (size_t)pack_len, 0);
    print_hex("wifi_beacon_frame", beacon, (size_t)beacon_len, 0);
    print_hex("wifi_nan_action_frame", nan, (size_t)nan_len, 0);
    printf("  \"reference_decode\": {\n");
    printf("    \"latitude\": %.7f, \"longitude\": %.7f,\n", location_back.Latitude, location_back.Longitude);
    printf("    \"direction\": %.2f, \"speed_horizontal\": %.2f, \"speed_vertical\": %.2f,\n",
           location_back.Direction, location_back.SpeedHorizontal, location_back.SpeedVertical);
    printf("    \"altitude_baro\": %.1f, \"altitude_geo\": %.1f, \"height\": %.1f, \"timestamp\": %.1f,\n",
           location_back.AltitudeBaro, location_back.AltitudeGeo, location_back.Height, location_back.TimeStamp);
    printf("    \"operator_latitude\": %.7f, \"operator_longitude\": %.7f, \"operator_altitude_geo\": %.1f,\n",
           system_back.OperatorLatitude, system_back.OperatorLongitude, system_back.OperatorAltitudeGeo);
    printf("    \"system_timestamp\": %u\n", system_back.Timestamp);
    printf("  }\n}\n");
    return 0;
}
