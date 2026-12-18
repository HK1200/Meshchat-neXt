package com.meshchatnext;

import static android.Manifest.permission.ACCESS_COARSE_LOCATION;
import static android.Manifest.permission.ACCESS_FINE_LOCATION;
import static android.Manifest.permission.NEARBY_WIFI_DEVICES;
import static org.junit.Assert.assertArrayEquals;
import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class NearbyWifiPermissionsTest {
    @Test
    public void android12And12LRequestBothButStillRequirePreciseAccess() {
        for (int sdk : new int[] { 31, 32 }) {
            assertEquals(ACCESS_FINE_LOCATION, NearbyWifiPermissions.required(sdk));
            assertArrayEquals(
                new String[] { ACCESS_FINE_LOCATION, ACCESS_COARSE_LOCATION },
                NearbyWifiPermissions.request(sdk)
            );
        }
    }

    @Test
    public void newerVersionsRequestOnlyNearbyWifi() {
        for (int sdk : new int[] { 33, 36 }) {
            assertEquals(NEARBY_WIFI_DEVICES, NearbyWifiPermissions.required(sdk));
            assertArrayEquals(new String[] { NEARBY_WIFI_DEVICES }, NearbyWifiPermissions.request(sdk));
        }
    }

    @Test
    public void legacyVersionsKeepExistingRequest() {
        for (int sdk : new int[] { 24, 30 }) {
            assertEquals(ACCESS_FINE_LOCATION, NearbyWifiPermissions.required(sdk));
            assertArrayEquals(new String[] { ACCESS_FINE_LOCATION }, NearbyWifiPermissions.request(sdk));
        }
    }
}
