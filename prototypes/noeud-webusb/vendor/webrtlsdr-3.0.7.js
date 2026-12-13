// src/rtlsdr/rtldevice.ts
var DirectSampling;
((DirectSampling) => {
  DirectSampling[DirectSampling["Off"] = 0] = "Off";
  DirectSampling[DirectSampling["I"] = 1] = "I";
  DirectSampling[DirectSampling["Q"] = 2] = "Q";
})(DirectSampling ||= {});
// src/errors.ts
class RadioError extends Error {
  constructor(message, typeOrOptions, options) {
    super(message, options !== undefined ? options : typeof typeOrOptions === "object" ? typeOrOptions : undefined);
    if (typeof typeOrOptions === "number") {
      this.type = typeOrOptions;
      this.name = `RadioError.${RadioErrorType[typeOrOptions]}`;
    }
  }
  type;
}
var RadioErrorType;
((RadioErrorType) => {
  RadioErrorType[RadioErrorType["NoUsbSupport"] = 0] = "NoUsbSupport";
  RadioErrorType[RadioErrorType["NoDeviceSelected"] = 1] = "NoDeviceSelected";
  RadioErrorType[RadioErrorType["UnsupportedDevice"] = 2] = "UnsupportedDevice";
  RadioErrorType[RadioErrorType["UsbTransferError"] = 3] = "UsbTransferError";
  RadioErrorType[RadioErrorType["TunerError"] = 4] = "TunerError";
})(RadioErrorType ||= {});

// src/rtlsdr/r8xx.ts
var STD_MUX_CFGS = [
  [0, 8, 2, 223],
  [50, 8, 2, 190],
  [55, 8, 2, 139],
  [60, 8, 2, 123],
  [65, 8, 2, 105],
  [70, 8, 2, 88],
  [75, 0, 2, 68],
  [90, 0, 2, 52],
  [110, 0, 2, 36],
  [140, 0, 2, 20],
  [180, 0, 2, 19],
  [250, 0, 2, 17],
  [280, 0, 2, 0],
  [310, 0, 65, 0],
  [588, 0, 64, 0]
];

class R8xx {
  com;
  i2c;
  muxCfgs;
  vcoPowerRef;
  static XTAL_FREQ = 28800000;
  static REGISTERS = [
    131,
    50,
    117,
    192,
    64,
    214,
    108,
    245,
    99,
    117,
    104,
    100,
    131,
    128,
    0,
    15,
    0,
    192,
    48,
    72,
    204,
    96,
    0,
    84,
    174,
    74,
    192
  ];
  static BIT_REVS = [
    0,
    8,
    4,
    12,
    2,
    10,
    6,
    14,
    1,
    9,
    5,
    13,
    3,
    11,
    7,
    15
  ];
  static IF_FREQ = 3570000;
  xtalFreq;
  hasPllLock;
  shadowRegs;
  static async check(com, i2c) {
    await com.openI2C();
    let found = false;
    try {
      let data = await com.getI2CReg(i2c, 0);
      found = data == 105;
    } catch {}
    await com.closeI2C();
    return found;
  }
  constructor(com, i2c, muxCfgs, vcoPowerRef) {
    this.com = com;
    this.i2c = i2c;
    this.muxCfgs = muxCfgs;
    this.vcoPowerRef = vcoPowerRef;
    this.xtalFreq = R8xx.XTAL_FREQ;
    this.hasPllLock = false;
    this.shadowRegs = new Uint8Array(R8xx.REGISTERS);
  }
  async setFrequency(freq) {
    await this._setMux(freq + R8xx.IF_FREQ);
    let actual = await this._setPll(freq + R8xx.IF_FREQ);
    return actual - R8xx.IF_FREQ;
  }
  async open() {
    await this.com.setDemodReg(1, 177, 26, 1);
    await this.com.setDemodReg(0, 8, 77, 1);
    await this.com.setDemodReg(1, 21, 1, 1);
    await this.com.openI2C();
    this.shadowRegs = new Uint8Array(R8xx.REGISTERS);
    await this.com.setI2CRegBuffer(this.i2c, 5, this.shadowRegs);
    await new Promise((r) => setTimeout(r, 5));
    await this._initElectronics();
    await this.com.closeI2C();
  }
  async close() {
    await this.com.openI2C();
    await this._writeRegMask(6, 177, 255);
    await this._writeRegMask(5, 179, 255);
    await this._writeRegMask(7, 58, 255);
    await this._writeRegMask(8, 64, 255);
    await this._writeRegMask(9, 192, 255);
    await this._writeRegMask(10, 58, 255);
    await this._writeRegMask(12, 53, 255);
    await this._writeRegMask(15, 104, 255);
    await this._writeRegMask(17, 3, 255);
    await this._writeRegMask(23, 244, 255);
    await this._writeRegMask(25, 12, 255);
    await this.com.closeI2C();
  }
  async setAutoGain() {
    await this._writeRegMask(5, 0, 16);
    await this._writeRegMask(7, 16, 16);
    await this._writeRegMask(12, 11, 159);
  }
  async setManualGain(gain) {
    let fullsteps = Math.floor(gain / 3.5);
    let halfsteps = gain - 3.5 * fullsteps >= 2.3 ? 1 : 0;
    if (fullsteps < 0)
      fullsteps = 0;
    if (fullsteps > 15)
      fullsteps = 15;
    if (fullsteps == 15)
      halfsteps = 0;
    let lnaValue = fullsteps + halfsteps;
    let mixerValue = fullsteps;
    await this._writeRegMask(5, 16, 16);
    await this._writeRegMask(7, 0, 16);
    await this._writeRegMask(12, 8, 159);
    await this._writeRegMask(5, lnaValue, 15);
    await this._writeRegMask(7, mixerValue, 15);
  }
  setXtalFrequency(xtalFreq) {
    this.xtalFreq = xtalFreq;
  }
  getIntermediateFrequency() {
    return R8xx.IF_FREQ;
  }
  getMinimumFrequency() {
    return R8xx.XTAL_FREQ;
  }
  async _calibrateFilter() {
    let firstTry = true;
    while (true) {
      await this._writeRegMask(11, 96, 96);
      await this._writeRegMask(15, 4, 4);
      await this._writeRegMask(16, 0, 3);
      await this._setPll(56000000);
      if (!this.hasPllLock) {
        throw new RadioError("PLL not locked -- cannot tune to the selected frequency.", 4 /* TunerError */);
      }
      await this._writeRegMask(11, 16, 16);
      await this._writeRegMask(11, 0, 16);
      await this._writeRegMask(15, 0, 4);
      let data = await this._readRegBuffer(0, 5);
      let arr = new Uint8Array(data);
      let filterCap = arr[4] & 15;
      if (filterCap == 15) {
        filterCap = 0;
      }
      if (filterCap == 0 || !firstTry) {
        return filterCap;
      }
      firstTry = false;
    }
  }
  async _setMux(freq) {
    let freqMhz = freq / 1e6;
    let i;
    for (i = 0;i < this.muxCfgs.length - 1; ++i) {
      if (freqMhz < this.muxCfgs[i + 1][0]) {
        break;
      }
    }
    let cfg = this.muxCfgs[i];
    await this._writeRegMask(23, cfg[1], 8);
    await this._writeRegMask(26, cfg[2], 195);
    await this._writeRegMask(27, cfg[3], 255);
    await this._writeRegMask(16, 0, 11);
    await this._writeRegMask(8, 0, 63);
    await this._writeRegMask(9, 0, 63);
  }
  async _setPll(freq) {
    let pllRef = Math.floor(this.xtalFreq);
    await this._writeRegMask(16, 0, 16);
    await this._writeRegMask(26, 0, 12);
    await this._writeRegMask(18, 128, 224);
    let divNum = Math.max(0, Math.min(6, Math.floor(Math.log(1770000000 / freq) / Math.LN2)));
    let mixDiv = 1 << divNum + 1;
    let data = await this._readRegBuffer(0, 5);
    let arr = new Uint8Array(data);
    let vcoFineTune = (arr[4] & 48) >> 4;
    if (vcoFineTune > this.vcoPowerRef) {
      divNum = Math.max(0, divNum - 1);
    } else if (vcoFineTune < this.vcoPowerRef) {
      divNum = Math.min(6, divNum + 1);
    }
    let vcoFreq = freq * mixDiv;
    let nint = Math.floor(vcoFreq / (2 * pllRef));
    let vcoFra = vcoFreq % (2 * pllRef);
    if (nint > 63) {
      this.hasPllLock = false;
      return 0;
    }
    let ni = Math.floor((nint - 13) / 4);
    let si = (nint - 13) % 4;
    let sdm = Math.min(65535, Math.floor(32768 * vcoFra / pllRef));
    this._setRegMask(16, divNum << 5, 224);
    this._setRegMask(18, vcoFra == 0 ? 8 : 0, 8);
    this._setRegMask(20, ni + (si << 6), 255);
    this._setRegMask(21, sdm & 255, 255);
    this._setRegMask(22, sdm >> 8, 255);
    await this._writeRegs(16, 7);
    await this._getPllLock();
    await this._writeRegMask(26, 8, 8);
    return 2 * pllRef * (nint + sdm / 65536) / mixDiv;
  }
  async _getPllLock() {
    let firstTry = true;
    while (true) {
      for (let i = 1;i <= 4; ++i) {
        let data = await this._readRegBuffer(0, 3);
        let arr = new Uint8Array(data);
        if (arr[2] & 64) {
          this.hasPllLock = true;
          return;
        }
        await new Promise((r) => setTimeout(r, i * 5));
      }
      if (!firstTry) {
        this.hasPllLock = false;
        return;
      }
      await this._writeRegMask(18, 96, 224);
      firstTry = false;
    }
  }
  async _initElectronics() {
    await this._writeRegMask(12, 0, 15);
    await this._writeRegMask(19, 49, 63);
    await this._writeRegMask(29, 0, 56);
    let filterCap = await this._calibrateFilter();
    await this._writeRegMask(10, 16 | filterCap, 31);
    await this._writeRegMask(11, 107, 239);
    await this._writeRegMask(7, 0, 128);
    await this._writeRegMask(6, 16, 48);
    await this._writeRegMask(30, 64, 96);
    await this._writeRegMask(5, 0, 128);
    await this._writeRegMask(31, 0, 128);
    await this._writeRegMask(15, 0, 128);
    await this._writeRegMask(25, 96, 96);
    await this._writeRegMask(29, 229, 199);
    await this._writeRegMask(28, 36, 248);
    await this._writeRegMask(13, 83, 255);
    await this._writeRegMask(14, 117, 255);
    await this._writeRegMask(5, 0, 96);
    await this._writeRegMask(6, 0, 8);
    await this._writeRegMask(17, 56, 8);
    await this._writeRegMask(23, 48, 48);
    await this._writeRegMask(10, 64, 96);
    await this._writeRegMask(29, 0, 56);
    await this._writeRegMask(28, 0, 4);
    await this._writeRegMask(6, 0, 64);
    await this._writeRegMask(26, 48, 48);
    await this._writeRegMask(29, 24, 56);
    await this._writeRegMask(28, 36, 4);
    await this._writeRegMask(30, 13, 31);
    await this._writeRegMask(26, 32, 48);
  }
  async _readRegBuffer(addr, length) {
    let data = await this.com.getI2CRegBuffer(this.i2c, addr, length);
    let buf = new Uint8Array(data);
    for (let i = 0;i < buf.length; ++i) {
      let b = buf[i];
      buf[i] = R8xx.BIT_REVS[b & 15] << 4 | R8xx.BIT_REVS[b >> 4];
    }
    return buf.buffer;
  }
  async _writeRegMask(addr, value, mask) {
    let rc = this.shadowRegs[addr - 5];
    let val = rc & ~mask | value & mask;
    this.shadowRegs[addr - 5] = val;
    await this.com.setI2CReg(this.i2c, addr, val);
  }
  _setRegMask(addr, value, mask) {
    let rc = this.shadowRegs[addr - 5];
    this.shadowRegs[addr - 5] = rc & ~mask | value & mask;
  }
  async _writeRegs(addr, length) {
    let start = addr - 5;
    await this.com.setI2CRegBuffer(this.i2c, addr, this.shadowRegs.subarray(start, start + length));
  }
}

// src/rtlsdr/r820t.ts
class R820T extends R8xx {
  static async maybeInit(com) {
    let found = await R8xx.check(com, 52);
    if (!found)
      return null;
    let tuner = new R820T(com);
    await tuner.open();
    return tuner;
  }
  constructor(com) {
    super(com, 52, STD_MUX_CFGS, 2);
  }
}

// src/rtlsdr/r828d.ts
class R828D extends R8xx {
  isRtlSdrBlogV4;
  input;
  static async maybeInit(com) {
    let found = await R8xx.check(com, 116);
    if (!found)
      return null;
    let { manufacturer, model } = com.getBranding();
    let isRtlSdrBlogV4 = manufacturer == "RTLSDRBlog" && model == "Blog V4";
    let tuner = new R828D(com, isRtlSdrBlogV4);
    await tuner.open();
    return tuner;
  }
  constructor(com, isRtlSdrBlogV4) {
    super(com, 116, isRtlSdrBlogV4 ? MUX_CFGS_RTLSDRBLOGV4 : STD_MUX_CFGS, 1);
    this.isRtlSdrBlogV4 = isRtlSdrBlogV4;
    this.input = -1;
  }
  async open() {
    await super.open();
    this.input = -1;
  }
  async setFrequency(freq) {
    let upconvert = 0;
    if (this.isRtlSdrBlogV4 && freq < 28800000) {
      upconvert = 28800000;
    }
    let actual = await super.setFrequency(freq + upconvert);
    if (this.isRtlSdrBlogV4) {
      let input = freq < 28800000 ? 2 : freq < 250000000 ? 1 : 0;
      if (this.input != input) {
        this.input = input;
        if (input == 0) {
          await this._writeRegMask(6, 0, 8);
          await this._writeRegMask(5, 0, 96);
        } else if (input == 1) {
          await this._writeRegMask(6, 0, 8);
          await this._writeRegMask(5, 96, 96);
        } else {
          await this._writeRegMask(6, 8, 8);
          await this._writeRegMask(5, 32, 96);
        }
        await this.com.setGpioOutput(5);
        await this.com.setGpioBit(5, input == 2 ? 0 : 1);
      }
    } else {
      let input = freq > 345000000 ? 0 : 1;
      if (this.input != input) {
        this.input = input;
        await this._writeRegMask(5, input == 0 ? 0 : 96, 96);
      }
    }
    return actual - upconvert;
  }
  getMinimumFrequency() {
    return this.isRtlSdrBlogV4 ? 0 : super.getMinimumFrequency();
  }
}
var MUX_CFGS_RTLSDRBLOGV4 = [
  [0, 0, 2, 223],
  [2.2, 8, 2, 223],
  [50, 8, 2, 190],
  [55, 8, 2, 139],
  [60, 8, 2, 123],
  [65, 8, 2, 105],
  [70, 8, 2, 88],
  [75, 8, 2, 68],
  [85, 0, 2, 68],
  [90, 0, 2, 52],
  [110, 0, 2, 36],
  [112, 8, 2, 36],
  [140, 8, 2, 20],
  [172, 0, 2, 20],
  [180, 0, 2, 19],
  [242, 8, 2, 19],
  [250, 8, 2, 17],
  [280, 8, 2, 0],
  [310, 8, 65, 0],
  [588, 8, 64, 0]
];

// src/rtlsdr/rtlcom.ts
class RtlCom {
  constructor(device) {
    this.device = device;
  }
  device;
  static WRITE_FLAG = 16;
  async claimInterface() {
    try {
      await this.device.claimInterface(0);
    } catch (e) {
      throw new RadioError("Could not connect to the RTL-SDR stick. Are you using it in another application?", 3 /* UsbTransferError */, { cause: e });
    }
  }
  async releaseInterface() {
    await this.device.releaseInterface(0);
  }
  getBranding() {
    return {
      manufacturer: this.device.manufacturerName,
      model: this.device.productName
    };
  }
  async setUsbReg(address, value, length) {
    await this._setReg(256, address, value, length);
  }
  async setSysReg(address, value) {
    await this._setReg(512, address, value, 1);
  }
  async getSysReg(address) {
    return this._getReg(512, address, 1);
  }
  async setDemodReg(page, addr, value, len) {
    await this._setRegBuffer(page, addr << 8 | 32, this._numberToBuffer(value, len, true));
    return this._getReg(10, 288, 1);
  }
  async getI2CReg(addr, reg) {
    await this._setRegBuffer(1536, addr, new Uint8Array([reg]).buffer);
    return this._getReg(1536, addr, 1);
  }
  async setI2CReg(addr, reg, value) {
    await this._setRegBuffer(1536, addr, new Uint8Array([reg, value]).buffer);
  }
  async getI2CRegBuffer(addr, reg, len) {
    await this._setRegBuffer(1536, addr, new Uint8Array([reg]).buffer);
    return this._getRegBuffer(1536, addr, len);
  }
  async setI2CRegBuffer(addr, reg, values) {
    let payload = new Uint8Array(8);
    for (let i = 0;i < values.length; i += 7) {
      let chunk = values.subarray(i, i + 7);
      payload[0] = reg + i;
      payload.set(chunk, 1);
      await this._setRegBuffer(1536, addr, payload.subarray(0, chunk.length + 1).buffer);
    }
  }
  async setGpioOutput(gpio) {
    gpio = 1 << gpio;
    let r = await this.getSysReg(12292);
    await this.setSysReg(12292, r & ~gpio);
    r = await this.getSysReg(12291);
    await this.setSysReg(12291, r | gpio);
  }
  async setGpioBit(gpio, val) {
    gpio = 1 << gpio;
    let r = await this.getSysReg(12289);
    r = val ? r | gpio : r & ~gpio;
    await this.setSysReg(12289, r);
  }
  async getSamples(length) {
    let result = await this.device.transferIn(1, length);
    if (result.status == "ok")
      return result.data.buffer;
    if (result.status == "stall") {
      await this.device.clearHalt("in", 1);
      return new ArrayBuffer(length);
    }
    throw new RadioError(`USB bulk read failed length 0x${length.toString(16)} status=${result.status}`, 3 /* UsbTransferError */);
  }
  async openI2C() {
    await this.setDemodReg(1, 1, 24, 1);
  }
  async closeI2C() {
    await this.setDemodReg(1, 1, 16, 1);
  }
  async close() {
    await this.device.close();
  }
  async _setReg(block, reg, value, length) {
    try {
      await this._writeCtrlMsg(reg, block | RtlCom.WRITE_FLAG, this._numberToBuffer(value, length));
    } catch (e) {
      throw new RadioError(`setReg failed block=0x${block.toString(16)} reg=${reg.toString(16)} value=${value.toString(16)} length=${length}`, 3 /* UsbTransferError */, { cause: e });
    }
  }
  async _getReg(block, reg, length) {
    try {
      return this._bufferToNumber(await this._readCtrlMsg(reg, block, length));
    } catch (e) {
      throw new RadioError(`getReg failed block=0x${block.toString(16)} reg=${reg.toString(16)} length=${length}`, 3 /* UsbTransferError */, { cause: e });
    }
  }
  async _setRegBuffer(block, reg, buffer) {
    try {
      await this._writeCtrlMsg(reg, block | RtlCom.WRITE_FLAG, buffer);
    } catch (e) {
      throw new RadioError(`setRegBuffer failed block=0x${block.toString(16)} reg=${reg.toString(16)}`, 3 /* UsbTransferError */, { cause: e });
    }
  }
  async _getRegBuffer(block, reg, length) {
    try {
      return this._readCtrlMsg(reg, block, length);
    } catch (e) {
      throw new RadioError(`getRegBuffer failed block=0x${block.toString(16)} reg=${reg.toString(16)} length=${length}`, 3 /* UsbTransferError */, { cause: e });
    }
  }
  _bufferToNumber(buffer) {
    let len = buffer.byteLength;
    let dv = new DataView(buffer);
    if (len == 0) {
      return 0;
    } else if (len == 1) {
      return dv.getUint8(0);
    } else if (len == 2) {
      return dv.getUint16(0, true);
    } else if (len == 4) {
      return dv.getUint32(0, true);
    }
    throw new RadioError(`Cannot parse ${len}-byte number`, 3 /* UsbTransferError */);
  }
  _numberToBuffer(value, len, opt_bigEndian) {
    let buffer = new ArrayBuffer(len);
    let dv = new DataView(buffer);
    if (len == 1) {
      dv.setUint8(0, value);
    } else if (len == 2) {
      dv.setUint16(0, value, !opt_bigEndian);
    } else if (len == 4) {
      dv.setUint32(0, value, !opt_bigEndian);
    } else {
      throw new RadioError(`Cannot write ${len}-byte number`, 3 /* UsbTransferError */);
    }
    return buffer;
  }
  async _readCtrlMsg(value, index, length) {
    let ti = {
      requestType: "vendor",
      recipient: "device",
      request: 0,
      value,
      index
    };
    let result = await this.device.controlTransferIn(ti, Math.max(8, length));
    for (let i = 1;result.status == "stall" && i <= 5; ++i) {
      await new Promise((r) => setTimeout(r, i * 5));
      result = await this.device.controlTransferIn(ti, Math.max(8, length));
    }
    if (result.status == "ok") {
      let d = result.data;
      return d.buffer.slice(d.byteOffset, d.byteOffset + length);
    }
    throw new RadioError(`USB read failed value=0x${value.toString(16)} index=0x${index.toString(16)} status=${result.status}`, 3 /* UsbTransferError */);
  }
  async _writeCtrlMsg(value, index, buffer) {
    let ti = {
      requestType: "vendor",
      recipient: "device",
      request: 0,
      value,
      index
    };
    let result = await this.device.controlTransferOut(ti, buffer);
    for (let i = 1;result.status == "stall" && i <= 5; ++i) {
      await new Promise((r) => setTimeout(r, i * 5));
      result = await this.device.controlTransferOut(ti, buffer);
    }
    if (result.status == "ok")
      return;
    throw new RadioError(`USB write failed value=0x${value.toString(16)} index=0x${index.toString(16)} status=${result.status}`, 3 /* UsbTransferError */);
  }
}

// src/rtlsdr/rtl2832u.ts
var TUNERS = [
  { vendorId: 3034, productId: 10290 },
  { vendorId: 3034, productId: 10296 }
];

class RTL2832U_Provider {
  constructor(options) {
    this.webusb = options?.webusb || navigator.usb;
    this.device = undefined;
  }
  webusb;
  device;
  async get() {
    if (this.device === undefined) {
      this.device = await this.getDevice();
    }
    await this.device.open();
    return RTL2832U.open(this.device);
  }
  async getDevice() {
    if (this.webusb === undefined) {
      throw new RadioError(`This browser does not support the WebUSB API`, 0 /* NoUsbSupport */);
    }
    try {
      return this.webusb.requestDevice({ filters: TUNERS });
    } catch (e) {
      throw new RadioError(`No device was selected`, 1 /* NoDeviceSelected */, { cause: e });
    }
  }
}

class RTL2832U {
  com;
  tuner;
  static XTAL_FREQ = 28800000;
  static BYTES_PER_SAMPLE = 2;
  constructor(com, tuner) {
    this.com = com;
    this.tuner = tuner;
    this.centerFrequency = 0;
    this.ppm = 0;
    this.gain = null;
    this.directSamplingMethod = 0 /* Off */;
    this.directSampling = 0 /* Off */;
    this.biasTeeEnabled = false;
    this.sampleRate = 0;
  }
  centerFrequency;
  ppm;
  gain;
  directSamplingMethod;
  directSampling;
  biasTeeEnabled;
  sampleRate;
  static async open(device) {
    let com = new RtlCom(device);
    await com.claimInterface();
    await RTL2832U._init(com);
    let tuner = await RTL2832U._findTuner(com);
    let rtl = new RTL2832U(com, tuner);
    await rtl.setGain(rtl.gain);
    await rtl.setFrequencyCorrection(rtl.ppm);
    return rtl;
  }
  static async _init(com) {
    await com.setUsbReg(8192, 9, 1);
    await com.setUsbReg(8536, 512, 2);
    await com.setUsbReg(8520, 528, 2);
    await com.setSysReg(12299, 34);
    await com.setSysReg(12288, 232);
    await com.setDemodReg(1, 1, 20, 1);
    await com.setDemodReg(1, 1, 16, 1);
    await com.setDemodReg(1, 21, 0, 1);
    await com.setDemodReg(1, 22, 0, 1);
    await com.setDemodReg(1, 23, 0, 1);
    await com.setDemodReg(1, 24, 0, 1);
    await com.setDemodReg(1, 25, 0, 1);
    await com.setDemodReg(1, 26, 0, 1);
    await com.setDemodReg(1, 27, 0, 1);
    await com.setDemodReg(1, 28, 202, 1);
    await com.setDemodReg(1, 29, 220, 1);
    await com.setDemodReg(1, 30, 215, 1);
    await com.setDemodReg(1, 31, 216, 1);
    await com.setDemodReg(1, 32, 224, 1);
    await com.setDemodReg(1, 33, 242, 1);
    await com.setDemodReg(1, 34, 14, 1);
    await com.setDemodReg(1, 35, 53, 1);
    await com.setDemodReg(1, 36, 6, 1);
    await com.setDemodReg(1, 37, 80, 1);
    await com.setDemodReg(1, 38, 156, 1);
    await com.setDemodReg(1, 39, 13, 1);
    await com.setDemodReg(1, 40, 113, 1);
    await com.setDemodReg(1, 41, 17, 1);
    await com.setDemodReg(1, 42, 20, 1);
    await com.setDemodReg(1, 43, 113, 1);
    await com.setDemodReg(1, 44, 116, 1);
    await com.setDemodReg(1, 45, 25, 1);
    await com.setDemodReg(1, 46, 65, 1);
    await com.setDemodReg(1, 47, 165, 1);
    await com.setDemodReg(0, 25, 5, 1);
    await com.setDemodReg(1, 147, 240, 1);
    await com.setDemodReg(1, 148, 15, 1);
    await com.setDemodReg(1, 17, 0, 1);
    await com.setDemodReg(1, 4, 0, 1);
    await com.setDemodReg(0, 97, 96, 1);
    await com.setDemodReg(0, 6, 128, 1);
    await com.setDemodReg(1, 177, 27, 1);
    await com.setDemodReg(0, 13, 131, 1);
  }
  static async _findTuner(com) {
    let tuner = await R820T.maybeInit(com);
    if (tuner === null)
      tuner = await R828D.maybeInit(com);
    if (tuner === null) {
      await com.releaseInterface();
      throw new RadioError("Sorry, your USB dongle has an unsupported tuner chip.", 2 /* UnsupportedDevice */);
    }
    return tuner;
  }
  async setSampleRate(rate) {
    this.sampleRate = rate;
    let ratio = Math.floor(this._getXtalFrequency() * (1 << 22) / rate);
    ratio &= 268435452;
    let realRate = Math.floor(this._getXtalFrequency() * (1 << 22) / ratio);
    await this.com.setDemodReg(1, 159, ratio >> 16 & 65535, 2);
    await this.com.setDemodReg(1, 161, ratio & 65535, 2);
    await this._resetDemodulator();
    return realRate;
  }
  async setFrequencyCorrection(ppm) {
    this.ppm = ppm;
    let ppmOffset = -1 * Math.floor(this.ppm * (1 << 24) / 1e6);
    await this.com.setDemodReg(1, 62, ppmOffset >> 8 & 63, 1);
    await this.com.setDemodReg(1, 63, ppmOffset & 255, 1);
    let xtalFrequency = this._getXtalFrequency();
    this.tuner.setXtalFrequency(xtalFrequency);
    let ifFreq = this.tuner.getIntermediateFrequency();
    if (ifFreq != 0) {
      await this._setIfFrequency(ifFreq);
    }
    if (this.centerFrequency != 0) {
      await this.setCenterFrequency(this.centerFrequency);
    }
    if (this.sampleRate != 0) {
      await this.setSampleRate(this.sampleRate);
    }
  }
  async _setIfFrequency(ifFreq) {
    let xtalFrequency = this._getXtalFrequency();
    let multiplier = -1 * Math.floor(ifFreq * (1 << 22) / xtalFrequency);
    await this.com.setDemodReg(1, 25, multiplier >> 16 & 63, 1);
    await this.com.setDemodReg(1, 26, multiplier >> 8 & 255, 1);
    await this.com.setDemodReg(1, 27, multiplier & 255, 1);
    return Math.floor(-1 * multiplier * xtalFrequency / (1 << 22));
  }
  getFrequencyCorrection() {
    return this.ppm;
  }
  async setGain(gain) {
    this.gain = gain;
    if (this.directSampling != 0 /* Off */) {
      await this._enableRtlAgc(gain == null);
    } else {
      await this.com.openI2C();
      if (this.gain === null) {
        await this.tuner.setAutoGain();
      } else {
        await this.tuner.setManualGain(this.gain);
      }
      await this.com.closeI2C();
    }
  }
  getGain() {
    return this.gain;
  }
  async enableBiasTee(enabled) {
    this.biasTeeEnabled = enabled;
    await this.com.setGpioOutput(0);
    await this.com.setGpioBit(0, enabled ? 1 : 0);
  }
  isBiasTeeEnabled() {
    return this.biasTeeEnabled;
  }
  async _enableRtlAgc(enable) {
    await this.com.setDemodReg(0, 25, enable ? 37 : 5, 1);
  }
  _getXtalFrequency() {
    return Math.floor(RTL2832U.XTAL_FREQ * (1 + this.ppm / 1e6));
  }
  async _resetDemodulator() {
    await this.com.setDemodReg(1, 1, 20, 1);
    await this.com.setDemodReg(1, 1, 16, 1);
  }
  async setCenterFrequency(freq) {
    await this._maybeSetDirectSampling(freq);
    let actualFreq;
    if (this.directSampling != 0 /* Off */) {
      actualFreq = await this._setIfFrequency(freq);
    } else {
      await this.com.openI2C();
      actualFreq = await this.tuner.setFrequency(freq);
      await this.com.closeI2C();
    }
    this.centerFrequency = freq;
    return actualFreq;
  }
  async setDirectSamplingMethod(method) {
    if (this.directSamplingMethod == method)
      return;
    this.directSamplingMethod = method;
    if (this.centerFrequency != 0) {
      await this.setCenterFrequency(this.centerFrequency);
    }
  }
  getDirectSamplingMethod() {
    return this.directSamplingMethod;
  }
  async _maybeSetDirectSampling(frequency) {
    let lowFrequency = frequency < this.tuner.getMinimumFrequency();
    let method = lowFrequency ? this.directSamplingMethod : 0 /* Off */;
    if (this.directSampling == method)
      return;
    const tunerWasOn = this.directSampling == 0 /* Off */;
    const useDirectSampling = method != 0 /* Off */;
    this.directSampling = method;
    if (useDirectSampling) {
      if (tunerWasOn) {
        await this.tuner.close();
      }
      await this.com.setDemodReg(1, 177, 26, 1);
      await this.com.setDemodReg(1, 21, 0, 1);
      let regValue = method == 1 /* I */ ? 128 : 144;
      await this.com.setDemodReg(0, 6, regValue, 1);
      await this._enableRtlAgc(this.gain == null);
    } else {
      await this.tuner.open();
      let ifFreq = this.tuner.getIntermediateFrequency();
      if (ifFreq != 0) {
        await this._setIfFrequency(ifFreq);
      }
      await this.com.setDemodReg(1, 21, 1, 1);
      await this.com.setDemodReg(0, 6, 128, 1);
      await this._enableRtlAgc(false);
      await this.setGain(this.getGain());
    }
  }
  async resetBuffer() {
    await this.com.setUsbReg(8520, 528, 2);
    await this.com.setUsbReg(8520, 0, 2);
  }
  async readSamples(length) {
    const data = await this.com.getSamples(length * RTL2832U.BYTES_PER_SAMPLE);
    const frequency = this.centerFrequency;
    const directSampling = this.directSampling != 0 /* Off */;
    return { frequency, directSampling, data };
  }
  async close() {
    await this.tuner.close();
    await this.com.releaseInterface();
    await this.com.close();
  }
}
export {
  DirectSampling,
  RTL2832U,
  RTL2832U_Provider
};
