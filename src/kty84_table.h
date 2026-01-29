#ifndef KTY84_TABLE_H
#define KTY84_TABLE_H

#include <Arduino.h>

const int NUM_TEMP_POINTS = 27;

struct TempResist {
    int temperature;
    int resistance;
};

const TempResist temp_resist_table[NUM_TEMP_POINTS] = {
    {20, 581},
    {25, 603},
    {30, 626},
    {35, 649},
    {40, 672},
    {45, 697},
    {50, 722},
    {55, 748},
    {60, 773},
    {65, 800},
    {70, 826},
    {75, 854},
    {80, 882},
    {85, 911},
    {90, 940},
    {95, 970},
    {100, 1000},
    {105, 1031},
    {110, 1062},
    {115, 1095},
    {120, 1127},
    {125, 1161},
    {130, 1194},
    {135, 1228},
    {140, 1262},
    {145, 1298},
    {150, 1334}
};

float get_temperature_from_resistance(float resistance) {
    // Find the two points in the table that bracket the resistance
    int i;
    for (i = 0; i < NUM_TEMP_POINTS - 1; i++) {
        if (resistance >= temp_resist_table[i].resistance && resistance <= temp_resist_table[i+1].resistance) {
            // Linear interpolation
            float temp_range = temp_resist_table[i+1].temperature - temp_resist_table[i].temperature;
            float resist_range = temp_resist_table[i+1].resistance - temp_resist_table[i].resistance;
            float resist_diff = resistance - temp_resist_table[i].resistance;
            return temp_resist_table[i].temperature + (resist_diff / resist_range) * temp_range;
        }
    }

    // Handle out of range values
    if (resistance < temp_resist_table[0].resistance) {
        return temp_resist_table[0].temperature; // Return min temp
    }
    if (resistance > temp_resist_table[NUM_TEMP_POINTS - 1].resistance) {
        return temp_resist_table[NUM_TEMP_POINTS - 1].temperature; // Return max temp
    }
    
    return -999; // Should not happen
}

#endif // KTY84_TABLE_H
