package com.openvag.diag

/**
 * ISO-TP (ISO 15765-2) frame reassembly over ELM327 text output.
 *
 * With ATH1 enabled the adapter prints one CAN frame per line, PCI byte
 * included, so anything longer than 7 data bytes — VIN, UDS DTC lists — arrives
 * split across lines and has to be stitched back together:
 *
 *   7E8 10 14 49 02 01 57 41 55     first frame, total length 0x014 = 20
 *   7E8 21 5A 5A 5A 38 4B 44 45     consecutive frame 1
 *   7E8 22 4D 56 43 44 53 30 31     consecutive frame 2
 */
object IsoTp {

    data class Message(val ecu: String, val data: List<Int>)

    private const val SINGLE_FRAME = 0x00
    private const val FIRST_FRAME = 0x10
    private const val CONSECUTIVE_FRAME = 0x20
    private const val FLOW_CONTROL = 0x30

    /**
     * Groups adapter lines by responding CAN ID and returns one payload per
     * message. Frames without a PCI byte (headers off, or an adapter that
     * hides framing) are passed through unchanged.
     */
    fun reassemble(lines: List<String>): List<Message> {
        val partial = LinkedHashMap<String, MutableList<Int>>()
        val expectedLength = HashMap<String, Int>()
        val complete = ArrayList<Message>()

        for (line in lines) {
            val ecu = HexUtil.detectEcu(line) ?: "ECU"
            val bytes = HexUtil.toBytes(line)
            if (bytes.isEmpty()) continue
            val pci = bytes[0]

            when (pci and 0xF0) {
                SINGLE_FRAME -> {
                    val len = pci and 0x0F
                    if (len in 1..7 && bytes.size > 1) {
                        complete.add(Message(ecu, bytes.drop(1).take(len)))
                    } else {
                        complete.add(Message(ecu, bytes))
                    }
                }

                FIRST_FRAME -> {
                    if (bytes.size < 3) continue
                    expectedLength[ecu] = ((pci and 0x0F) shl 8) or bytes[1]
                    partial[ecu] = bytes.drop(2).toMutableList()
                }

                CONSECUTIVE_FRAME -> {
                    val buffer = partial[ecu] ?: continue
                    buffer.addAll(bytes.drop(1))
                    val total = expectedLength[ecu] ?: continue
                    if (buffer.size >= total) {
                        complete.add(Message(ecu, buffer.take(total)))
                        partial.remove(ecu)
                        expectedLength.remove(ecu)
                    }
                }

                FLOW_CONTROL -> Unit // the adapter handles flow control itself

                else -> complete.add(Message(ecu, bytes))
            }
        }

        // A truncated transfer is still worth parsing: report what arrived.
        for ((ecu, buffer) in partial) {
            if (buffer.isNotEmpty()) complete.add(Message(ecu, buffer))
        }
        return complete
    }
}
