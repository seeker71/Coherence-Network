package com.coherence.sema.core

// Lets a phone kept for Sema alone make this app its device owner:
//
//   adb shell dpm set-device-owner com.coherence.sema/.core.SemaDeviceAdminReceiver
//
// Updating itself needs none of this (see SelfUpdate). The receiver holds no policy: the app never
// locks, wipes, or restricts the device.

import android.app.admin.DeviceAdminReceiver

class SemaDeviceAdminReceiver : DeviceAdminReceiver()
