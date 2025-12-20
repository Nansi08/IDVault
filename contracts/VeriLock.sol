// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract VeriLock {
    struct Document {
        string docName;
        string docHash;
        string ipfsCid;
        bool isVerified;
        bool canAccess;
        string vcCid;
        uint256 uploadedAt;
        address owner;
    }

    mapping(address => Document[]) private studentDocuments;

    address public owner;
    address public college;
    mapping(address => bool) public authorizedCompanies;

    event DocumentUploaded(
        address indexed student,
        uint256 indexed documentId,
        string docName,
        string docHash,
        string ipfsCid
    );
    event AccessGranted(address indexed student, uint256 indexed documentId);
    event AccessRevoked(address indexed student, uint256 indexed documentId);
    event DocumentVerified(
        address indexed student,
        uint256 indexed documentId,
        string docHash,
        string ipfsCid
    );
    event VCCidStored(address indexed student, uint256 indexed documentId, string vcCid);
    event CompanyAuthorizationUpdated(address indexed company, bool allowed);
    event CollegeUpdated(address indexed newCollege);

    modifier onlyOwner() {
        require(msg.sender == owner, "VeriLock: caller is not owner");
        _;
    }

    modifier onlyCollege() {
        require(msg.sender == college, "VeriLock: caller is not college");
        _;
    }

    modifier documentExists(address student, uint256 documentId) {
        require(documentId < studentDocuments[student].length, "VeriLock: invalid document id");
        _;
    }

    modifier onlyDocumentOwner(uint256 documentId) {
        require(
            documentId < studentDocuments[msg.sender].length,
            "VeriLock: invalid document id"
        );
        require(
            studentDocuments[msg.sender][documentId].owner == msg.sender,
            "VeriLock: not document owner"
        );
        _;
    }

    constructor(address collegeAddress) {
        owner = msg.sender;
        college = collegeAddress;
        emit CollegeUpdated(collegeAddress);
    }

    function setCollege(address newCollege) external onlyOwner {
        require(newCollege != address(0), "VeriLock: invalid college");
        college = newCollege;
        emit CollegeUpdated(newCollege);
    }

    function updateCompanyAuthorization(address company, bool allowed) external onlyCollege {
        require(company != address(0), "VeriLock: invalid company");
        authorizedCompanies[company] = allowed;
        emit CompanyAuthorizationUpdated(company, allowed);
    }

    function uploadDocument(
        string calldata docName,
        string calldata docHash,
        string calldata ipfsCid
    ) external returns (uint256) {
        require(bytes(docName).length > 0, "VeriLock: empty name");
        require(bytes(docHash).length > 0, "VeriLock: empty hash");
        require(bytes(ipfsCid).length > 0, "VeriLock: empty cid");

        Document memory doc = Document({
            docName: docName,
            docHash: docHash,
            ipfsCid: ipfsCid,
            isVerified: false,
            canAccess: false,
            vcCid: "",
            uploadedAt: block.timestamp,
            owner: msg.sender
        });

        studentDocuments[msg.sender].push(doc);
        uint256 documentId = studentDocuments[msg.sender].length - 1;
        emit DocumentUploaded(msg.sender, documentId, docName, docHash, ipfsCid);
        return documentId;
    }

    function giveAccess(uint256 documentId) external onlyDocumentOwner(documentId) {
        Document storage doc = studentDocuments[msg.sender][documentId];
        require(!doc.canAccess, "VeriLock: already granted");
        doc.canAccess = true;
        emit AccessGranted(msg.sender, documentId);
    }

    function revokeAccess(uint256 documentId) external onlyDocumentOwner(documentId) {
        Document storage doc = studentDocuments[msg.sender][documentId];
        require(doc.canAccess, "VeriLock: already revoked");
        doc.canAccess = false;
        emit AccessRevoked(msg.sender, documentId);
    }

    function verifyDocument(
        address student,
        uint256 documentId
    ) external onlyCollege documentExists(student, documentId) {
        Document storage doc = studentDocuments[student][documentId];
        require(doc.canAccess, "VeriLock: access not granted");
        require(!doc.isVerified, "VeriLock: already verified");
        doc.isVerified = true;
        emit DocumentVerified(student, documentId, doc.docHash, doc.ipfsCid);
    }

    function storeVCCid(
        address student,
        uint256 documentId,
        string calldata vcCid
    ) external onlyCollege documentExists(student, documentId) {
        require(bytes(vcCid).length > 0, "VeriLock: empty VC cid");
        Document storage doc = studentDocuments[student][documentId];
        require(doc.isVerified, "VeriLock: not verified");
        doc.vcCid = vcCid;
        emit VCCidStored(student, documentId, vcCid);
    }

    function getDocumentsByStudent(
        address student
    ) external view returns (Document[] memory docs) {
        require(
            msg.sender == student || msg.sender == college || msg.sender == owner,
            "VeriLock: not authorized"
        );
        return studentDocuments[student];
    }

    function getVerifiedDocuments(
        address student
    ) external view returns (Document[] memory) {
        require(
            msg.sender == student ||
                msg.sender == college ||
                authorizedCompanies[msg.sender] ||
                msg.sender == owner,
            "VeriLock: not authorized"
        );

        Document[] storage docs = studentDocuments[student];
        uint256 count;
        for (uint256 i = 0; i < docs.length; i++) {
            if (docs[i].isVerified && docs[i].canAccess) {
                count++;
            }
        }

        Document[] memory verifiedDocs = new Document[](count);
        uint256 index;
        for (uint256 i = 0; i < docs.length; i++) {
            if (docs[i].isVerified && docs[i].canAccess) {
                verifiedDocs[index] = docs[i];
                index++;
            }
        }
        return verifiedDocs;
    }

    function getDocument(
        address student,
        uint256 documentId
    ) external view documentExists(student, documentId) returns (Document memory) {
        require(
            msg.sender == student ||
                msg.sender == college ||
                authorizedCompanies[msg.sender] ||
                msg.sender == owner,
            "VeriLock: not authorized"
        );
        return studentDocuments[student][documentId];
    }

    function documentCount(address student) external view returns (uint256) {
        return studentDocuments[student].length;
    }
}
