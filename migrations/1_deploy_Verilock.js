const VeriLock = artifacts.require("VeriLock");

module.exports = async function (deployer, network, accounts) {
  const collegeAddress = accounts[1] || accounts[0];
  await deployer.deploy(VeriLock, collegeAddress);
};
