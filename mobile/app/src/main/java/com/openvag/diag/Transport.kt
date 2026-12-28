package com.openvag.diag

import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothSocket
import java.io.IOException
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.util.UUID

/**
 * Byte-stream transport to an ELM327-class adapter.
 *
 * Mirrors the two connection paths used by the Python tooling in this project:
 * an rfcomm serial binding (Bluetooth SPP) and a raw TCP socket (Wi-Fi adapters).
 */
interface Transport {
    val label: String
    fun open()
    fun write(data: ByteArray)
    fun read(buffer: ByteArray): Int
    fun close()
    val isOpen: Boolean
}

class BluetoothTransport(
    private val device: BluetoothDevice,
    private val timeoutMs: Int = 10_000
) : Transport {

    companion object {
        /** Standard Serial Port Profile UUID used by every ELM327 clone. */
        val SPP_UUID: UUID = UUID.fromString("00001101-0000-1000-8000-00805F9B34FB")
    }

    private var socket: BluetoothSocket? = null
    private var input: InputStream? = null
    private var output: OutputStream? = null

    @get:SuppressLint("MissingPermission")
    override val label: String
        get() = runCatching { device.name ?: device.address }.getOrDefault(device.address)

    override val isOpen: Boolean
        get() = socket?.isConnected == true

    @SuppressLint("MissingPermission")
    override fun open() {
        BluetoothAdapter.getDefaultAdapter()?.cancelDiscovery()
        val s = try {
            device.createRfcommSocketToServiceRecord(SPP_UUID)
        } catch (e: IOException) {
            throw IOException("Cannot create RFCOMM socket: ${e.message}", e)
        }
        try {
            s.connect()
        } catch (e: IOException) {
            // Many clone adapters fail on the public API and need the hidden channel-1 fallback.
            runCatching { s.close() }
            val fallback = try {
                val m = device.javaClass.getMethod("createRfcommSocket", Int::class.javaPrimitiveType)
                m.invoke(device, 1) as BluetoothSocket
            } catch (e2: Exception) {
                throw IOException("RFCOMM connect failed: ${e.message}", e)
            }
            fallback.connect()
            socket = fallback
            input = fallback.inputStream
            output = fallback.outputStream
            return
        }
        socket = s
        input = s.inputStream
        output = s.outputStream
    }

    override fun write(data: ByteArray) {
        val o = output ?: throw IOException("Transport not open")
        o.write(data)
        o.flush()
    }

    override fun read(buffer: ByteArray): Int {
        val i = input ?: throw IOException("Transport not open")
        return i.read(buffer)
    }

    override fun close() {
        runCatching { input?.close() }
        runCatching { output?.close() }
        runCatching { socket?.close() }
        input = null; output = null; socket = null
    }
}

class WifiTransport(
    private val host: String,
    private val port: Int,
    private val connectTimeoutMs: Int = 8_000,
    private val readTimeoutMs: Int = 5_000
) : Transport {

    private var socket: Socket? = null

    override val label: String get() = "$host:$port"

    override val isOpen: Boolean
        get() = socket?.let { it.isConnected && !it.isClosed } == true

    override fun open() {
        val s = Socket()
        s.tcpNoDelay = true
        s.soTimeout = readTimeoutMs
        s.connect(InetSocketAddress(host, port), connectTimeoutMs)
        socket = s
    }

    override fun write(data: ByteArray) {
        val s = socket ?: throw IOException("Transport not open")
        s.getOutputStream().write(data)
        s.getOutputStream().flush()
    }

    override fun read(buffer: ByteArray): Int {
        val s = socket ?: throw IOException("Transport not open")
        return s.getInputStream().read(buffer)
    }

    override fun close() {
        runCatching { socket?.close() }
        socket = null
    }
}
