# AWS CardDemo Codebase Understanding Evaluation

This document contains 20 rigorous questions designed to evaluate an AI system's ability to understand the AWS CardDemo COBOL codebase **without access to external documentation**. These questions require deep analysis of source code, copybooks, JCL, BMS maps, and CSD definitions.

---

## Questions and Ground Truth Answers

### Question 1: Program-Transaction Mapping
**Question:** What is the CICS transaction ID that invokes the login/signon functionality, and which COBOL program handles this transaction?

**Ground Truth Answer:** The transaction ID is `CC00` and it invokes the `COSGN00C` program. This can be determined by examining the CARDDEMO.CSD file which contains the CICS resource definitions mapping transactions to programs, and by reading the COSGN00C.cbl source file which handles user authentication.

---

### Question 2: Data Relationships
**Question:** Describe the relationship between the ACCTDAT, CARDDAT, and CCXREF VSAM files. What is the purpose of the cross-reference file?

**Ground Truth Answer:** The system maintains a relationship where accounts (ACCTDAT) are linked to credit cards (CARDDAT) through the cross-reference file (CCXREF). The CCXREF file serves as a lookup table that maps card numbers to account IDs, enabling the system to determine which account a card belongs to. This is a 1:1:1 relationship model where one customer has one account which has one card. The cross-reference uses a composite key structure defined in the CVACT03Y copybook with a 50-byte record length.

---

### Question 3: Authentication Mechanism
**Question:** How does the CardDemo application authenticate users? What field in the user security record determines whether a user has administrative privileges?

**Ground Truth Answer:** Authentication is handled by the COSGN00C program which reads the USRSEC VSAM file using the user ID as the key. It compares the entered password against the stored USR-PWD field. The USR-TYPE field (defined in the CSUSR01Y copybook) determines the user's role: 'A' indicates an administrator who gets routed to the Admin Menu (CA00/COADM01C), while 'U' indicates a regular user who gets routed to the Main Menu (CM00/COMEN01C).

---

### Question 4: Record Layouts
**Question:** What is the record length of the account master file, and what copybook defines its structure? List three key fields stored in an account record.

**Ground Truth Answer:** The account master file (ACCTDAT) has a record length of 300 bytes, and its structure is defined in the CVACT01Y copybook. Key fields include:
1. `ACCT-ID` (PIC 9(11)) - The 11-digit account identifier used as the primary key
2. `ACCT-ACTIVE-STATUS` (PIC X(01)) - Contains 'Y' or 'N' indicating active/inactive status
3. `ACCT-CURR-BAL` (PIC S9(10)V99) - The current account balance as a signed decimal

---

### Question 5: Batch Processing Sequence
**Question:** What is the correct sequence of batch jobs that should run during nightly processing to post transactions and calculate interest? Name the specific programs these jobs execute.

**Ground Truth Answer:** The correct sequence is:
1. `CLOSEFIL` - Closes VSAM files from CICS control
2. `TRANBKP` - Backs up the transaction file before processing
3. `POSTTRAN` - Executes CBTRN02C to post daily transactions from the feed file
4. `INTCALC` - Executes CBACT04C to calculate interest on outstanding balances
5. `TRANBKP` - Creates another backup after processing
6. `COMBTRAN` - Uses SORT utility to merge transaction files
7. `CREASTMT` - Executes CBSTM03A to generate customer statements
8. `OPENFIL` - Reopens files for CICS access

---

### Question 6: BMS Map Association
**Question:** Which BMS mapset is used by the bill payment screen, and what is the associated COBOL program and transaction ID?

**Ground Truth Answer:** The bill payment functionality uses:
- BMS Mapset: `COBIL00`
- COBOL Program: `COBIL00C`
- Transaction ID: `CB00`

This can be verified by examining the BMS source file in the `/app/bms` directory and the CSD resource definitions.

---

### Question 7: Alternate Index Usage
**Question:** The CardDemo application uses VSAM alternate indexes. Identify one AIX file, explain what base file it indexes, and describe a use case for this alternate access path.

**Ground Truth Answer:** The `CARDAIX` file (AWS.M2.CARDDEMO.CARDDATA.VSAM.AIX.PATH) is an alternate index on the CARDDAT base file. While the CARDDAT file is primarily keyed by card number, the alternate index allows lookups by a different key (such as account ID). This enables the application to find all cards associated with a particular account without scanning the entire card file. The CICS file definition shows CARDAIX is used in programs like COCRDLIC when listing cards by account.

---

### Question 8: Communication Area
**Question:** What is the purpose of the COCOM01Y copybook, and how is it used for inter-program communication in CICS?

**Ground Truth Answer:** The COCOM01Y copybook defines the Communication Area (COMMAREA) structure used to pass data between CICS programs. When one program transfers control to another (using XCTL or LINK), the COMMAREA preserves state information, user context, selected record keys, and navigation data. This allows the modular program architecture to maintain conversational state across pseudo-conversational CICS transactions without storing data in temporary storage.

---

### Question 9: Transaction Categories
**Question:** What file stores transaction category information, and what is its record layout (copybook name and record length)?

**Ground Truth Answer:** Transaction category information is stored in AWS.M2.CARDDEMO.TRANCATG.PS with a record length of 60 bytes (FB format). The structure is defined in the CVTRA04Y copybook. This reference data file classifies transactions into categories for reporting and processing purposes.

---

### Question 10: Program Naming Convention
**Question:** Explain the naming convention used for COBOL programs in CardDemo. How can you distinguish between online CICS programs and batch programs by their names?

**Ground Truth Answer:** CardDemo uses a consistent naming convention:
- **CO*** prefix - CICS online programs (e.g., COSGN00C, COMEN01C, COACTVWC). These must be compiled with the CICS translator and linked with CICS stubs.
- **CB*** prefix - Batch COBOL programs (e.g., CBTRN02C, CBACT04C, CBSTM03A). These are compiled with standard COBOL and run as batch jobs via JCL.
- **CV*** prefix - Copybooks containing data structures (e.g., CVACT01Y, CVTRA06Y)
- The suffix typically includes a two-digit sequence number and 'C' for COBOL source.

---

### Question 11: Interest Calculation
**Question:** Which batch program is responsible for calculating interest on account balances? What JCL job invokes this program?

**Ground Truth Answer:** The program `CBACT04C` performs interest calculations on account balances. It is invoked by the `INTCALC` JCL job. This program reads the ACCTDAT VSAM file, processes accounts with outstanding balances, calculates interest based on account rules, and updates the ACCT-CURR-BAL field. The program uses COMP-3 (packed decimal) fields for precise financial calculations.

---

### Question 12: Statement Generation
**Question:** Describe the statement generation process. What program generates statements, what output formats are produced, and how does the system manage historical statement retention?

**Ground Truth Answer:** Statement generation is handled by the `CBSTM03A` program (with CBSTM03B as an alternate variant), invoked by the `CREASTMT` JCL job. The program produces output in two formats:
1. AWS.M2.CARDDEMO.STATEMNT.PS - Print-ready format for physical statements
2. AWS.M2.CARDDEMO.STATEMNT.HTML - Web-viewable format

Historical retention is managed using Generation Data Groups (GDG), which are defined by the DEFGDGB JCL job. GDGs automatically maintain multiple generations of statement files with automatic rotation.

---

### Question 13: Error Handling Pattern
**Question:** How does CardDemo handle VSAM file operation errors in CICS programs? Describe the pattern using the RESP field.

**Ground Truth Answer:** CardDemo uses the CICS RESP option for error handling:
```cobol
EXEC CICS READ
    FILE(file-name)
    INTO(record-area)
    RIDFLD(key-field)
    RESP(WS-RESP-CD)
END-EXEC
```
After the operation, the program uses EVALUATE to check WS-RESP-CD:
- `DFHRESP(NORMAL)` - Operation successful, continue processing
- `DFHRESP(NOTFND)` - Record not found, display user-friendly message
- `DFHRESP(DUPKEY)` - Duplicate key on write attempt
- `OTHER` - Unexpected error, invoke error handling routine

This pattern avoids ABEND conditions and provides graceful error recovery with meaningful messages to users.

---

### Question 14: Admin Menu Options
**Question:** What functionality is available from the Admin Menu (CA00 transaction)? List the sub-transactions and their purposes.

**Ground Truth Answer:** The Admin Menu (CA00/COADM01C) provides user management capabilities:
1. `CU00` (COUSR00C) - List all user accounts in the system
2. `CU01` (COUSR01C) - Create a new user account
3. `CU02` (COUSR02C) - Modify an existing user's profile
4. `CU03` (COUSR03C) - Delete/remove user access

With the optional DB2 feature enabled, additional options include:
- Option 05: List/Update Transaction Types (CTLI/COTRNLIC)
- Option 06: Maintain Transaction Types (CTTU/COTRNTYC)

---

### Question 15: Daily Transaction Processing
**Question:** Explain how daily transactions flow from input to the main transaction file. What copybook defines the daily transaction input layout, and what program performs the posting?

**Ground Truth Answer:** Daily transactions are received in the file AWS.M2.CARDDEMO.DALYTRAN.PS, which uses the CVTRA06Y copybook (350-byte FB records) for its layout. The `POSTTRAN` JCL job invokes the `CBTRN02C` program which:
1. Reads transactions from the daily feed file
2. Validates each transaction against account/card data
3. Creates records in the TRANSACT VSAM file (also 350-byte records per CVTRA05Y)
4. Updates affected account balances in ACCTDAT
5. Maintains transaction counts and control totals

---

### Question 16: Card Data Structure
**Question:** What sensitive data is stored in the card record, and what are the PIC clauses for the card number and CVV fields?

**Ground Truth Answer:** The card record (defined in CVACT02Y/CVCRD01Y copybooks with 150-byte length) contains sensitive payment card data:
- `CARD-NUM` (PIC X(16)) - The 16-character credit card number
- `CARD-CVV-CD` (PIC 9(03)) - The 3-digit Card Verification Value
- `CARD-ACCT-ID` (PIC 9(11)) - Reference to the owning account

The CVV is stored as a numeric field for validation during card-not-present transactions. In a production system, this would require PCI-DSS compliance controls.

---

### Question 17: CICS Resource Definitions
**Question:** Where are the CICS resource definitions (programs, transactions, files, mapsets) maintained for CardDemo? What file contains these definitions?

**Ground Truth Answer:** CICS resource definitions are maintained in the `CARDDEMO.CSD` file located in the `/app/csd` directory. This file contains definitions that can be loaded using DFHCSDUP utility or defined online using CEDA transactions. The CSD includes:
- DEFINE PROGRAM entries for all CO* and CB* programs
- DEFINE TRANSACTION entries mapping transaction IDs to programs
- DEFINE FILE entries for VSAM files with their access characteristics
- DEFINE MAPSET entries for BMS screen definitions
- GROUP definitions to organize resources (e.g., CARDDEMO group)

---

### Question 18: Customer FICO Score
**Question:** The customer record stores credit scoring information. What field contains this data, what is its PIC clause, and in which copybook is it defined?

**Ground Truth Answer:** The customer FICO credit score is stored in the `CUST-FICO-CREDIT-SCORE` field, defined with PIC 9(03) (a 3-digit numeric field allowing scores from 000-999). This field is part of the customer data structure defined in the `CVCUS01Y` copybook, which defines the 500-byte customer record stored in the CUSTDAT VSAM file. This score would be used for credit decisioning and risk assessment.

---

### Question 19: Assembler Utility Programs
**Question:** CardDemo includes two assembler utility programs. Identify them and explain their purposes in the application.

**Ground Truth Answer:** The two assembler programs are:
1. `MVSWAIT/MVSWAITI` - Timer/wait control utility used by the WAITSTEP job and COBSWAIT COBOL program. This provides precise timing delays for batch job synchronization, allowing jobs to wait for file availability or system events.
2. `COBDATFT` - Date formatting utility that handles date conversion and formatting operations. This is used by various programs that need to convert between different date formats (Julian, Gregorian, database formats) or format dates for display on screens and reports.

These assembler routines provide system-level functions that are more efficient or only possible in assembler.

---

### Question 20: Optional Feature Integration
**Question:** CardDemo supports optional DB2, IMS, and MQ integration. Describe one use case for each technology and identify a transaction or program that uses it.

**Ground Truth Answer:**

**DB2 Integration:**
- Use Case: Transaction type reference data management - storing, querying, and maintaining transaction type definitions in a relational database
- Programs: COTRNTYC (CTTU transaction) for adding transaction types, COTRNLIC (CTLI transaction) for listing/updating/deleting types
- Batch: COBTUDT for table maintenance via MNTTRDB2 job

**IMS DB Integration:**
- Use Case: Hierarchical customer data retrieval for authorization processing - accessing customer segments and dependent data efficiently
- Programs: COPAUS0C (CPVS) for pending authorization summary, COPAUS1C (CPVD) for authorization details
- Provides hierarchical database access for complex customer data structures

**MQ Integration:**
- Use Case: Asynchronous credit card authorization request simulation - decoupling authorization requests from immediate response
- Programs: CODATE01 (CDRD) for system date inquiry via message queue, COACCT01 (CDRA) for account details inquiry via MQ
- Enables asynchronous processing patterns and integration with external authorization systems

---

## Evaluation Scoring Guide

### Depth of Understanding Levels

| Level | Description | Question Types |
|-------|-------------|----------------|
| **Basic** | Can identify program names and file associations | Q1, Q6, Q10 |
| **Intermediate** | Understands data relationships and processing flows | Q2, Q4, Q9, Q15 |
| **Advanced** | Comprehends architecture patterns and integration points | Q3, Q7, Q8, Q13 |
| **Expert** | Can explain batch orchestration and optional features | Q5, Q11, Q12, Q14, Q17, Q20 |
| **Deep Technical** | Understands low-level implementation details | Q16, Q18, Q19 |

### Scoring Rubric

For each question:
- **3 points**: Complete and accurate answer demonstrating deep code understanding
- **2 points**: Mostly correct with minor gaps or imprecisions
- **1 point**: Partially correct but missing key details
- **0 points**: Incorrect or unable to answer

**Maximum Score: 60 points**

| Score Range | Rating |
|-------------|--------|
| 54-60 | Excellent - Expert-level understanding |
| 45-53 | Good - Strong working knowledge |
| 36-44 | Satisfactory - Basic competency |
| 27-35 | Needs Improvement - Significant gaps |
| Below 27 | Insufficient - Limited understanding |

---

## Notes for Evaluators

1. **Code-Only Constraint**: The AI being evaluated should only have access to the source code files (CBL, CPY, BMS, JCL, CSD) and NOT this document or any external documentation.

2. **Partial Credit**: Award partial credit for answers that demonstrate reasonable inference from code, even if not perfectly accurate.

3. **Code References**: Bonus consideration should be given for answers that cite specific file locations, line numbers, or code snippets as evidence.

4. **Alternative Valid Answers**: Some questions may have multiple valid approaches or interpretations based on code analysis. Accept reasonable alternatives.

5. **Time Consideration**: A reasonable evaluation session should allow 60-90 minutes for a comprehensive assessment.
