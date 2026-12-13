package fr.hackathon54.agent

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.os.Handler
import android.os.Looper
import android.os.ParcelUuid
import fr.hackathon54.coeur.BleAdvertisement
import fr.hackathon54.coeur.BleSighting
import fr.hackathon54.coeur.remoteid.Transports

class BleScanner(
    context: Context,
    private val filters: List<ScanFilter>,
    private val scanMode: Int,
    private val onResult: (ScanResult) -> Unit,
) {
    private val adapter = context.getSystemService(BluetoothManager::class.java)?.adapter
    private val handler = Handler(Looper.getMainLooper())
    private var isScanning = false
    var failure: String? = null
        private set
    var restarts = 0
        private set

    val isAvailable: Boolean get() = adapter != null
    val isOn: Boolean get() = adapter?.isEnabled == true
    val supportsLongRange: Boolean get() = adapter?.isLeCodedPhySupported == true
    val supportsExtendedAdvertising: Boolean get() = adapter?.isLeExtendedAdvertisingSupported == true

    private val callback = object : ScanCallback() {
        override fun onScanResult(callbackType: Int, result: ScanResult) {
            handler.post { onResult(result) }
        }

        override fun onBatchScanResults(results: MutableList<ScanResult>) {
            handler.post { results.forEach(onResult) }
        }

        override fun onScanFailed(errorCode: Int) {
            handler.post {
                isScanning = false
                failure = "échec du scan BLE (code $errorCode)"
            }
        }
    }

    private val restart = object : Runnable {
        override fun run() {
            stopScan()
            startScan()
            restarts += 1
            handler.postDelayed(this, RESTART_PERIOD_MS)
        }
    }

    fun start() {
        startScan()
        handler.postDelayed(restart, RESTART_PERIOD_MS)
    }

    fun stop() {
        handler.removeCallbacks(restart)
        stopScan()
    }

    @SuppressLint("MissingPermission")
    private fun startScan() {
        val scanner = adapter?.takeIf { it.isEnabled }?.bluetoothLeScanner ?: run {
            failure = "Bluetooth éteint ou absent"
            return
        }
        val settings = ScanSettings.Builder()
            .setScanMode(scanMode)
            .apply {
                if (supportsExtendedAdvertising || supportsLongRange) {
                    setLegacy(false)
                    setPhy(ScanSettings.PHY_LE_ALL_SUPPORTED)
                }
            }
            .build()
        runCatching { scanner.startScan(filters, settings, callback) }
            .onSuccess {
                isScanning = true
                failure = null
            }
            .onFailure { failure = "scan BLE refusé : ${it.message}" }
    }

    @SuppressLint("MissingPermission")
    private fun stopScan() {
        if (!isScanning) return
        runCatching { adapter?.bluetoothLeScanner?.stopScan(callback) }
        isScanning = false
    }

    companion object {
        private const val RESTART_PERIOD_MS = 10 * 60 * 1000L
        private val remoteIdService = ParcelUuid.fromString(Transports.ASTM_SERVICE_UUID128)

        fun forRemoteId(context: Context, onSighting: (BleSighting) -> Unit): BleScanner {
            val filter = ScanFilter.Builder()
                .setServiceData(remoteIdService, byteArrayOf(Transports.ASTM_APP_CODE.toByte()), byteArrayOf(0xFF.toByte()))
                .build()
            return BleScanner(context, listOf(filter), ScanSettings.SCAN_MODE_LOW_LATENCY) { result ->
                remoteIdSighting(result)?.let(onSighting)
            }
        }

        fun forEverything(context: Context, onAdvertisement: (BleAdvertisement) -> Unit): BleScanner =
            BleScanner(context, emptyList(), ScanSettings.SCAN_MODE_BALANCED) { result -> onAdvertisement(advertisement(result)) }

        private fun remoteIdSighting(result: ScanResult): BleSighting? {
            val serviceData = result.scanRecord?.getServiceData(remoteIdService) ?: return null
            return BleSighting(
                mac = result.device.address.lowercase(),
                rssiDbm = result.rssi,
                serviceData = serviceData,
                isCodedPhy = result.primaryPhy == BluetoothDevice.PHY_LE_CODED,
            )
        }

        private fun advertisement(result: ScanResult): BleAdvertisement {
            val record = result.scanRecord
            val announcedServices = record?.serviceUuids.orEmpty().map { it.uuid.toString() }
            val servicesWithData = record?.serviceData?.keys.orEmpty().map { it.uuid.toString() }
            val manufacturerData = record?.manufacturerSpecificData
            val manufacturerIds = (0 until (manufacturerData?.size() ?: 0)).map { manufacturerData!!.keyAt(it) }
            return BleAdvertisement(
                mac = result.device.address.lowercase(),
                name = record?.deviceName?.takeIf { it.isNotBlank() },
                rssiDbm = result.rssi,
                serviceUuids = (announcedServices + servicesWithData).distinct(),
                manufacturerIds = manufacturerIds,
                isLongRange = result.primaryPhy == BluetoothDevice.PHY_LE_CODED,
            )
        }
    }
}
