package com.meshchatnext;

import android.Manifest;
import android.os.Build;

final class NearbyWifiPermissions {
    private NearbyWifiPermissions() {}

    static String required(int sdk) {
        return sdk >= Build.VERSION_CODES.TIRAMISU
            ? Manifest.permission.NEARBY_WIFI_DEVICES
            : Manifest.permission.ACCESS_FINE_LOCATION;
    }

    static String[] request(int sdk) {
        // Android 12 can ignore a fine-only request. Approximate access alone
        // still does not authorize nearby Wi-Fi discovery on these releases.
        if (sdk == Build.VERSION_CODES.S || sdk == Build.VERSION_CODES.S_V2) {
            return new String[] { required(sdk), Manifest.permission.ACCESS_COARSE_LOCATION };
        }
        return new String[] { required(sdk) };
    }
}
