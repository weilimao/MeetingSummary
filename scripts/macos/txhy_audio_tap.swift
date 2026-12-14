// macOS 14.2+ CoreAudio Process Tap helper emitting 16kHz mono s16le PCM to stdout.
// Build: swiftc -O -framework CoreAudio -framework AudioToolbox -o txhy-audio-tap txhy_audio_tap.swift

import AudioToolbox
import CoreAudio
import Foundation

struct CliOptions {
    var targetSampleRate: Double = 16000.0
    var chunkMs: Int = 200
}

func parseArgs() -> CliOptions {
    var opts = CliOptions()
    let args = CommandLine.arguments
    var i = 1
    while i < args.count {
        if args[i] == "--sample-rate", i + 1 < args.count, let v = Double(args[i + 1]), v >= 8000 {
            opts.targetSampleRate = v
            i += 2
            continue
        }
        if args[i] == "--chunk-ms", i + 1 < args.count, let v = Int(args[i + 1]), v >= 20 {
            opts.chunkMs = v
            i += 2
            continue
        }
        i += 1
    }
    return opts
}

@available(macOS 14.2, *)
final class GlobalAudioTapRunner {
    private let targetSampleRate: Double
    private var tapID: AudioObjectID = kAudioObjectUnknown
    private var aggregateDeviceID: AudioObjectID = kAudioObjectUnknown
    private var ioProcID: AudioDeviceIOProcID?
    private var converter: AudioConverterRef?
    private var srcFormat = AudioStreamBasicDescription()
    private var dstFormat = AudioStreamBasicDescription()
    private let outHandle = FileHandle.standardOutput

    init(targetSampleRate: Double) {
        self.targetSampleRate = targetSampleRate
    }

    func start() throws {
        let tapDescription = CATapDescription(stereoGlobalTapButExcludeProcesses: [])
        tapDescription.muteBehavior = .unmuted
        tapDescription.name = "TXHYMeetingSummarySystemTap"

        var createdTapID: AudioObjectID = kAudioObjectUnknown
        var err = AudioHardwareCreateProcessTap(tapDescription, &createdTapID)
        guard err == noErr, createdTapID != kAudioObjectUnknown else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "AudioHardwareCreateProcessTap failed (\(err))",
            ])
        }
        self.tapID = createdTapID

        var formatSize = UInt32(MemoryLayout<AudioStreamBasicDescription>.size)
        var tapASBD = AudioStreamBasicDescription()
        var formatAddress = AudioObjectPropertyAddress(
            mSelector: kAudioTapPropertyFormat,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        err = AudioObjectGetPropertyData(createdTapID, &formatAddress, 0, nil, &formatSize, &tapASBD)
        guard err == noErr else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "Failed querying tap stream format (\(err))",
            ])
        }

        var uidString: CFString = "" as CFString
        var uidSize = UInt32(MemoryLayout<CFString>.size)
        var uidAddress = AudioObjectPropertyAddress(
            mSelector: kAudioTapPropertyUID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        err = AudioObjectGetPropertyData(createdTapID, &uidAddress, 0, nil, &uidSize, &uidString)
        guard err == noErr else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "Failed querying tap UID (\(err))",
            ])
        }

        let aggregateUID = "com.txhy.meetingsummary.tap.\(UUID().uuidString)"
        let tapEntry: [String: Any] = [
            kAudioSubTapUIDKey: uidString as String,
            kAudioSubTapDriftCompensationKey: true,
        ]
        let aggDesc: [String: Any] = [
            kAudioAggregateDeviceNameKey: "TXHY Process Tap Aggregate",
            kAudioAggregateDeviceUIDKey: aggregateUID,
            kAudioAggregateDeviceIsPrivateKey: true,
            kAudioAggregateDeviceIsStackedKey: false,
            kAudioAggregateDeviceTapAutoStartKey: true,
            kAudioAggregateDeviceTapListKey: [tapEntry],
        ]

        var aggID: AudioObjectID = kAudioObjectUnknown
        err = AudioHardwareCreateAggregateDevice(aggDesc as CFDictionary, &aggID)
        guard err == noErr, aggID != kAudioObjectUnknown else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "AudioHardwareCreateAggregateDevice failed (\(err))",
            ])
        }
        self.aggregateDeviceID = aggID

        self.srcFormat = tapASBD
        self.dstFormat = AudioStreamBasicDescription(
            mSampleRate: targetSampleRate,
            mFormatID: kAudioFormatLinearPCM,
            mFormatFlags: kLinearPCMFormatFlagIsSignedInteger | kLinearPCMFormatFlagIsPacked,
            mBytesPerPacket: 2,
            mFramesPerPacket: 1,
            mBytesPerFrame: 2,
            mChannelsPerFrame: 1,
            mBitsPerChannel: 16,
            mReserved: 0
        )

        var conv: AudioConverterRef?
        err = AudioConverterNew(&self.srcFormat, &self.dstFormat, &conv)
        guard err == noErr, let validConv = conv else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "AudioConverterNew failed (\(err))",
            ])
        }
        self.converter = validConv

        var procID: AudioDeviceIOProcID?
        err = AudioDeviceCreateIOProcIDWithBlock(&procID, aggID, nil) { [weak self] _, inInputData, _, _, _ in
            self?.handleInput(inInputData)
        }
        guard err == noErr, let validProcID = procID else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "AudioDeviceCreateIOProcIDWithBlock failed (\(err))",
            ])
        }
        self.ioProcID = validProcID

        err = AudioDeviceStart(aggID, validProcID)
        guard err == noErr else {
            throw NSError(domain: NSOSStatusErrorDomain, code: Int(err), userInfo: [
                NSLocalizedDescriptionKey: "AudioDeviceStart failed (\(err))",
            ])
        }
    }

    private func handleInput(_ inputListPtr: UnsafePointer<AudioBufferList>) {
        guard let conv = self.converter else { return }
        let inputList = inputListPtr.pointee
        guard inputList.mNumberBuffers > 0 else { return }
        let firstBuf = inputList.mBuffers
        guard firstBuf.mData != nil, firstBuf.mDataByteSize > 0 else { return }

        let bytesPerFrame = max(1, Int(srcFormat.mBytesPerFrame))
        let inFrames = Int(firstBuf.mDataByteSize) / bytesPerFrame
        guard inFrames > 0 else { return }

        let ratio = targetSampleRate / max(1.0, srcFormat.mSampleRate)
        let outCapacityFrames = max(64, Int(ceil(Double(inFrames) * ratio)) + 32)
        let outByteSize = outCapacityFrames * Int(dstFormat.mBytesPerFrame)
        var outData = Data(count: outByteSize)

        let provided = Unmanaged.passUnretained(InputBufferBox(ptr: inputListPtr, frameCount: UInt32(inFrames))).toOpaque()
        var outPackets = UInt32(outCapacityFrames)

        let status = outData.withUnsafeMutableBytes { rawOut -> OSStatus in
            var outBufList = AudioBufferList(
                mNumberBuffers: 1,
                mBuffers: AudioBuffer(
                    mNumberChannels: 1,
                    mDataByteSize: UInt32(outByteSize),
                    mData: rawOut.baseAddress
                )
            )
            return AudioConverterFillComplexBuffer(
                conv,
                { _, ioNumberDataPackets, ioData, _, inUserData in
                    guard let userData = inUserData else {
                        ioNumberDataPackets.pointee = 0
                        return noErr
                    }
                    let box = Unmanaged<InputBufferBox>.fromOpaque(userData).takeUnretainedValue()
                    if box.consumed {
                        ioNumberDataPackets.pointee = 0
                        return noErr
                    }
                    box.consumed = true
                    ioNumberDataPackets.pointee = box.frameCount
                    let src = box.ptr.pointee
                    ioData.pointee.mNumberBuffers = src.mNumberBuffers
                    ioData.pointee.mBuffers = src.mBuffers
                    return noErr
                },
                provided,
                &outPackets,
                &outBufList,
                nil
            )
        }

        if (status == noErr || outPackets > 0), outPackets > 0 {
            let validBytes = Int(outPackets) * Int(dstFormat.mBytesPerFrame)
            outHandle.write(outData.prefix(validBytes))
        }
    }

    func stop() {
        if aggregateDeviceID != kAudioObjectUnknown, let proc = ioProcID {
            AudioDeviceStop(aggregateDeviceID, proc)
            AudioDeviceDestroyIOProcID(aggregateDeviceID, proc)
            ioProcID = nil
        }
        if let conv = converter {
            AudioConverterDispose(conv)
            converter = nil
        }
        if aggregateDeviceID != kAudioObjectUnknown {
            AudioHardwareDestroyAggregateDevice(aggregateDeviceID)
            aggregateDeviceID = kAudioObjectUnknown
        }
        if tapID != kAudioObjectUnknown {
            AudioHardwareDestroyProcessTap(tapID)
            tapID = kAudioObjectUnknown
        }
    }
}

private final class InputBufferBox {
    let ptr: UnsafePointer<AudioBufferList>
    let frameCount: UInt32
    var consumed = false

    init(ptr: UnsafePointer<AudioBufferList>, frameCount: UInt32) {
        self.ptr = ptr
        self.frameCount = frameCount
    }
}

let opts = parseArgs()
guard #available(macOS 14.2, *) else {
    FileHandle.standardError.write(Data("CoreAudio Process Tap requires macOS 14.2 or later.\n".utf8))
    exit(2)
}

let runner = GlobalAudioTapRunner(targetSampleRate: opts.targetSampleRate)
do {
    try runner.start()
} catch {
    FileHandle.standardError.write(Data("Failed to start Process Tap: \(error.localizedDescription)\n".utf8))
    exit(1)
}

signal(SIGTERM) { _ in exit(0) }
signal(SIGINT) { _ in exit(0) }
RunLoop.main.run()
