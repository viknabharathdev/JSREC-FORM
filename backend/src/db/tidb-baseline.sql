-- TiDB schema for Alembic 0018 and V2 revision 2, ordered by foreign-key dependencies.

CREATE TABLE IF NOT EXISTS `academic_year` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(32) NOT NULL,
  `starts_on` date NOT NULL,
  `ends_on` date NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name` (`name`),
  CONSTRAINT `ck_academic_year_dates` CHECK ((`starts_on` < `ends_on`))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `alembic_version` (
  `version_num` varchar(32) NOT NULL,
  PRIMARY KEY (`version_num`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `auth_throttle` (
  `key` varchar(64) NOT NULL,
  `bucket` int NOT NULL,
  `attempts` int NOT NULL,
  PRIMARY KEY (`key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `demo_account` (
  `id` int NOT NULL AUTO_INCREMENT,
  `identity_key` varchar(24) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `session_version` varchar(32) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `identity_key` (`identity_key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `department` (
  `id` int NOT NULL AUTO_INCREMENT,
  `code` varchar(32) NOT NULL,
  `name` varchar(120) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `code` (`code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `faculty` (
  `id` int NOT NULL AUTO_INCREMENT,
  `staff_code` varchar(48) NOT NULL,
  `name` varchar(160) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `staff_code` (`staff_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `institutional_setting` (
  `key` varchar(32) NOT NULL,
  `value` varchar(32) NOT NULL,
  PRIMARY KEY (`key`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `jsrec_v2_revision` (
  `version` int NOT NULL,
  `applied_at` datetime NOT NULL,
  PRIMARY KEY (`version`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `section` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(32) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `student` (
  `id` int NOT NULL AUTO_INCREMENT,
  `registration_number` varchar(48) NOT NULL,
  `name` varchar(160) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `registration_number` (`registration_number`),
  KEY `ix_student_name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `year_level` (
  `id` int NOT NULL AUTO_INCREMENT,
  `name` varchar(32) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `name` (`name`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `academic_year_archive` (
  `academic_year_id` int NOT NULL,
  `archived_at` datetime NOT NULL,
  PRIMARY KEY (`academic_year_id`),
  CONSTRAINT `academic_year_archive_ibfk_1` FOREIGN KEY (`academic_year_id`) REFERENCES `academic_year` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `account` (
  `id` int NOT NULL AUTO_INCREMENT,
  `identifier` varchar(48) NOT NULL,
  `password_hash` varchar(255) NOT NULL,
  `role` varchar(10) NOT NULL,
  `active` tinyint(1) NOT NULL DEFAULT '0',
  `student_id` int DEFAULT NULL,
  `faculty_id` int DEFAULT NULL,
  `department_id` int DEFAULT NULL,
  `mentor_enabled` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id`),
  UNIQUE KEY `identifier` (`identifier`),
  UNIQUE KEY `student_id` (`student_id`),
  UNIQUE KEY `faculty_id` (`faculty_id`),
  KEY `department_id` (`department_id`),
  CONSTRAINT `account_ibfk_1` FOREIGN KEY (`student_id`) REFERENCES `student` (`id`),
  CONSTRAINT `account_ibfk_2` FOREIGN KEY (`faculty_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `account_ibfk_3` FOREIGN KEY (`department_id`) REFERENCES `department` (`id`),
  CONSTRAINT `ck_account_role_profile` CHECK ((((`role` = _utf8mb4'student') and (`student_id` is not null) and (`faculty_id` is null) and (`department_id` is null) and (`mentor_enabled` = false)) or ((`role` = _utf8mb4'faculty') and (`student_id` is null) and (`faculty_id` is not null)) or ((`role` = _utf8mb4'hod') and (`student_id` is null) and (`faculty_id` is not null) and (`department_id` is not null) and (`mentor_enabled` = false)) or ((`role` = _utf8mb4'admin') and (`student_id` is null) and (`faculty_id` is null) and (`department_id` is null) and (`mentor_enabled` = false))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `class_folder` (
  `id` int NOT NULL AUTO_INCREMENT,
  `academic_year_id` int NOT NULL,
  `department_id` int NOT NULL,
  `year_level_id` int NOT NULL,
  `section_id` int NOT NULL,
  `name` varchar(160) NOT NULL,
  `archived_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_class_folder_coordinates` (`academic_year_id`,`department_id`,`year_level_id`,`section_id`),
  UNIQUE KEY `uq_class_folder_id_year` (`id`,`academic_year_id`),
  KEY `ix_class_folder_academic_year_id` (`academic_year_id`),
  KEY `ix_class_folder_department_id` (`department_id`),
  KEY `ix_class_folder_section_id` (`section_id`),
  KEY `ix_class_folder_year_level_id` (`year_level_id`),
  CONSTRAINT `class_folder_ibfk_1` FOREIGN KEY (`academic_year_id`) REFERENCES `academic_year` (`id`),
  CONSTRAINT `class_folder_ibfk_2` FOREIGN KEY (`department_id`) REFERENCES `department` (`id`),
  CONSTRAINT `class_folder_ibfk_3` FOREIGN KEY (`section_id`) REFERENCES `section` (`id`),
  CONSTRAINT `class_folder_ibfk_4` FOREIGN KEY (`year_level_id`) REFERENCES `year_level` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `department_archive` (
  `department_id` int NOT NULL,
  `archived_at` datetime NOT NULL,
  PRIMARY KEY (`department_id`),
  CONSTRAINT `department_archive_ibfk_1` FOREIGN KEY (`department_id`) REFERENCES `department` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `department_hod` (
  `department_id` int NOT NULL,
  `faculty_id` int NOT NULL,
  PRIMARY KEY (`department_id`),
  KEY `ix_department_hod_faculty_id` (`faculty_id`),
  CONSTRAINT `department_hod_ibfk_1` FOREIGN KEY (`department_id`) REFERENCES `department` (`id`),
  CONSTRAINT `department_hod_ibfk_2` FOREIGN KEY (`faculty_id`) REFERENCES `faculty` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `mentor_group` (
  `id` int NOT NULL AUTO_INCREMENT,
  `academic_year_id` int NOT NULL,
  `mentor_id` int NOT NULL,
  `name` varchar(160) NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_mentor_group_id_year` (`id`,`academic_year_id`),
  UNIQUE KEY `uq_mentor_group_owner_year_name` (`mentor_id`,`academic_year_id`,`name`),
  KEY `ix_mentor_group_academic_year_id` (`academic_year_id`),
  CONSTRAINT `mentor_group_ibfk_1` FOREIGN KEY (`academic_year_id`) REFERENCES `academic_year` (`id`),
  CONSTRAINT `mentor_group_ibfk_2` FOREIGN KEY (`mentor_id`) REFERENCES `faculty` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `semester` (
  `id` int NOT NULL AUTO_INCREMENT,
  `academic_year_id` int NOT NULL,
  `name` varchar(48) NOT NULL,
  `starts_on` date NOT NULL,
  `ends_on` date NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_semester_year_name` (`academic_year_id`,`name`),
  UNIQUE KEY `uq_semester_id_year` (`id`,`academic_year_id`),
  CONSTRAINT `semester_ibfk_1` FOREIGN KEY (`academic_year_id`) REFERENCES `academic_year` (`id`),
  CONSTRAINT `ck_semester_dates` CHECK ((`starts_on` < `ends_on`))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `signature_version` (
  `id` int NOT NULL AUTO_INCREMENT,
  `reviewer_id` int NOT NULL,
  `storage_key` varchar(32) NOT NULL,
  `sha256` varchar(64) NOT NULL,
  `created_at` datetime NOT NULL,
  `activated_at` datetime NOT NULL,
  `active_slot` int DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_signature_version_owner` (`id`,`reviewer_id`),
  UNIQUE KEY `storage_key` (`storage_key`),
  UNIQUE KEY `uq_signature_version_active` (`reviewer_id`,`active_slot`),
  CONSTRAINT `signature_version_ibfk_1` FOREIGN KEY (`reviewer_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `ck_signature_version_active` CHECK (((`active_slot` is null) or (`active_slot` = 1)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `student_academic_year` (
  `student_id` int NOT NULL,
  `academic_year_id` int NOT NULL,
  PRIMARY KEY (`student_id`,`academic_year_id`),
  KEY `ix_student_academic_year_academic_year_id` (`academic_year_id`),
  CONSTRAINT `student_academic_year_ibfk_1` FOREIGN KEY (`academic_year_id`) REFERENCES `academic_year` (`id`),
  CONSTRAINT `student_academic_year_ibfk_2` FOREIGN KEY (`student_id`) REFERENCES `student` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `account_contact` (
  `account_id` int NOT NULL,
  `phone` varchar(32) NOT NULL,
  PRIMARY KEY (`account_id`),
  CONSTRAINT `account_contact_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `account_recovery` (
  `account_id` int NOT NULL,
  `digest` varchar(64) NOT NULL,
  `expires_at` datetime NOT NULL,
  PRIMARY KEY (`account_id`),
  UNIQUE KEY `digest` (`digest`),
  CONSTRAINT `account_recovery_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `account_session` (
  `token_digest` varchar(64) NOT NULL,
  `account_id` int NOT NULL,
  `created_at` datetime NOT NULL,
  `expires_at` datetime NOT NULL,
  `revoked_at` datetime DEFAULT NULL,
  PRIMARY KEY (`token_digest`),
  KEY `ix_account_session_account_id` (`account_id`),
  CONSTRAINT `account_session_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `administrative_event` (
  `id` int NOT NULL AUTO_INCREMENT,
  `actor_id` int DEFAULT NULL,
  `action` varchar(40) NOT NULL,
  `subject` varchar(120) NOT NULL,
  `occurred_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_administrative_event_actor_id` (`actor_id`),
  KEY `ix_administrative_event_occurred_at` (`occurred_at`),
  CONSTRAINT `administrative_event_ibfk_1` FOREIGN KEY (`actor_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `administrator` (
  `account_id` int NOT NULL,
  `name` varchar(160) NOT NULL,
  `scopes` varchar(100) NOT NULL,
  PRIMARY KEY (`account_id`),
  CONSTRAINT `administrator_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `auth_event` (
  `id` int NOT NULL AUTO_INCREMENT,
  `account_id` int DEFAULT NULL,
  `role` varchar(10) NOT NULL,
  `action` varchar(24) NOT NULL,
  `network_key` varchar(64) DEFAULT NULL,
  `occurred_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_auth_event_account_id` (`account_id`),
  KEY `ix_auth_event_occurred_at` (`occurred_at`),
  CONSTRAINT `auth_event_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `class_advisor_assignment` (
  `id` int NOT NULL AUTO_INCREMENT,
  `class_folder_id` int NOT NULL,
  `advisor_id` int NOT NULL,
  `starts_on` date NOT NULL,
  `ends_on` date DEFAULT NULL,
  `active_slot` int GENERATED ALWAYS AS ((case when (`ends_on` is null) then 1 else NULL end)) STORED,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_class_advisor_start` (`class_folder_id`,`starts_on`),
  UNIQUE KEY `uq_class_advisor_active` (`class_folder_id`,`active_slot`),
  KEY `ix_class_advisor_assignment_advisor_id` (`advisor_id`),
  CONSTRAINT `class_advisor_assignment_ibfk_1` FOREIGN KEY (`advisor_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `class_advisor_assignment_ibfk_2` FOREIGN KEY (`class_folder_id`) REFERENCES `class_folder` (`id`),
  CONSTRAINT `ck_class_advisor_dates` CHECK (((`ends_on` is null) or (`starts_on` < `ends_on`)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `class_enrollment` (
  `id` int NOT NULL AUTO_INCREMENT,
  `student_id` int NOT NULL,
  `academic_year_id` int NOT NULL,
  `class_folder_id` int NOT NULL,
  `starts_on` date NOT NULL,
  `ends_on` date DEFAULT NULL,
  `active_slot` int GENERATED ALWAYS AS ((case when (`ends_on` is null) then 1 else NULL end)) STORED,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_class_enrollment_start` (`student_id`,`academic_year_id`,`starts_on`),
  UNIQUE KEY `uq_class_enrollment_active` (`student_id`,`academic_year_id`,`active_slot`),
  KEY `ix_class_enrollment_folder_year` (`class_folder_id`,`academic_year_id`),
  CONSTRAINT `fk_class_enrollment_folder_year` FOREIGN KEY (`class_folder_id`, `academic_year_id`) REFERENCES `class_folder` (`id`, `academic_year_id`),
  CONSTRAINT `fk_class_enrollment_student_year` FOREIGN KEY (`student_id`, `academic_year_id`) REFERENCES `student_academic_year` (`student_id`, `academic_year_id`),
  CONSTRAINT `ck_class_enrollment_dates` CHECK (((`ends_on` is null) or (`starts_on` < `ends_on`)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `mentor_assignment` (
  `id` int NOT NULL AUTO_INCREMENT,
  `student_id` int NOT NULL,
  `academic_year_id` int NOT NULL,
  `mentor_group_id` int NOT NULL,
  `starts_on` date NOT NULL,
  `ends_on` date DEFAULT NULL,
  `active_slot` int GENERATED ALWAYS AS ((case when (`ends_on` is null) then 1 else NULL end)) STORED,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_mentor_assignment_active` (`student_id`,`academic_year_id`,`active_slot`),
  KEY `ix_mentor_assignment_group_year` (`mentor_group_id`,`academic_year_id`),
  CONSTRAINT `fk_mentor_assignment_group_year` FOREIGN KEY (`mentor_group_id`, `academic_year_id`) REFERENCES `mentor_group` (`id`, `academic_year_id`),
  CONSTRAINT `fk_mentor_assignment_student_year` FOREIGN KEY (`student_id`, `academic_year_id`) REFERENCES `student_academic_year` (`student_id`, `academic_year_id`),
  CONSTRAINT `ck_mentor_assignment_dates` CHECK (((`ends_on` is null) or (`starts_on` <= `ends_on`)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `roster_import_draft` (
  `id` int NOT NULL AUTO_INCREMENT,
  `actor_id` int NOT NULL,
  `content` mediumtext NOT NULL,
  `expires_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_roster_import_draft_actor_id` (`actor_id`),
  KEY `ix_roster_import_draft_expires_at` (`expires_at`),
  CONSTRAINT `roster_import_draft_ibfk_1` FOREIGN KEY (`actor_id`) REFERENCES `account` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `semester_archive` (
  `semester_id` int NOT NULL,
  `archived_at` datetime NOT NULL,
  PRIMARY KEY (`semester_id`),
  CONSTRAINT `semester_archive_ibfk_1` FOREIGN KEY (`semester_id`) REFERENCES `semester` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `semester_number` (
  `semester_id` int NOT NULL,
  `year_level_id` int NOT NULL,
  `number` int NOT NULL,
  PRIMARY KEY (`semester_id`,`year_level_id`),
  KEY `ix_semester_number_year_level_id` (`year_level_id`),
  CONSTRAINT `semester_number_ibfk_1` FOREIGN KEY (`semester_id`) REFERENCES `semester` (`id`),
  CONSTRAINT `semester_number_ibfk_2` FOREIGN KEY (`year_level_id`) REFERENCES `year_level` (`id`),
  CONSTRAINT `ck_semester_number_positive` CHECK ((`number` > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `semester_sheet` (
  `id` int NOT NULL AUTO_INCREMENT,
  `student_id` int NOT NULL,
  `academic_year_id` int NOT NULL,
  `semester_id` int NOT NULL,
  `download_enabled` tinyint(1) NOT NULL DEFAULT '0',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_semester_sheet_student_term` (`student_id`,`semester_id`),
  KEY `ix_semester_sheet_semester_year` (`semester_id`,`academic_year_id`),
  KEY `ix_semester_sheet_student_year` (`student_id`,`academic_year_id`),
  CONSTRAINT `fk_semester_sheet_semester_year` FOREIGN KEY (`semester_id`, `academic_year_id`) REFERENCES `semester` (`id`, `academic_year_id`),
  CONSTRAINT `fk_semester_sheet_student_year` FOREIGN KEY (`student_id`, `academic_year_id`) REFERENCES `student_academic_year` (`student_id`, `academic_year_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `signature_version_image` (
  `version_id` int NOT NULL,
  `content` mediumblob NOT NULL,
  PRIMARY KEY (`version_id`),
  CONSTRAINT `fk_v2_signature_image_version` FOREIGN KEY (`version_id`) REFERENCES `signature_version` (`id`),
  CONSTRAINT `ck_v2_signature_image_size` CHECK ((length(`content`) between 1 and 9437184))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `staff_department_setup` (
  `account_id` int NOT NULL,
  `department_id` int NOT NULL,
  `confirmed_at` datetime DEFAULT NULL,
  PRIMARY KEY (`account_id`),
  KEY `department_id` (`department_id`),
  CONSTRAINT `staff_department_setup_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`),
  CONSTRAINT `staff_department_setup_ibfk_2` FOREIGN KEY (`department_id`) REFERENCES `department` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `application` (
  `id` int NOT NULL AUTO_INCREMENT,
  `sheet_id` int NOT NULL,
  `kind` varchar(8) NOT NULL,
  `from_date` date NOT NULL,
  `to_date` date NOT NULL,
  `description` varchar(500) NOT NULL,
  `mentor_informed` tinyint(1) NOT NULL,
  `advisor_informed` tinyint(1) NOT NULL,
  `submitted_at` datetime NOT NULL,
  `status` varchar(24) NOT NULL DEFAULT 'pending_mentor',
  `mentor_id` int NOT NULL,
  `advisor_id` int NOT NULL,
  `request_digest` varchar(64) NOT NULL,
  `class_folder_id` int DEFAULT NULL,
  `hod_id` int DEFAULT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_application_sheet_request` (`sheet_id`,`request_digest`),
  KEY `ix_application_mentor_id` (`mentor_id`),
  KEY `ix_application_advisor_id` (`advisor_id`),
  KEY `ix_application_class_folder_id` (`class_folder_id`),
  KEY `ix_application_hod_id` (`hod_id`),
  CONSTRAINT `application_ibfk_1` FOREIGN KEY (`sheet_id`) REFERENCES `semester_sheet` (`id`),
  CONSTRAINT `application_ibfk_2` FOREIGN KEY (`mentor_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `application_ibfk_3` FOREIGN KEY (`advisor_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `fk_application_class_folder` FOREIGN KEY (`class_folder_id`) REFERENCES `class_folder` (`id`),
  CONSTRAINT `fk_application_hod` FOREIGN KEY (`hod_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `ck_application_dates` CHECK ((`from_date` <= `to_date`)),
  CONSTRAINT `ck_application_kind` CHECK ((`kind` in (_utf8mb4'leave',_utf8mb4'od'))),
  CONSTRAINT `ck_application_status` CHECK ((`status` in (_utf8mb4'pending_mentor',_utf8mb4'pending_advisor',_utf8mb4'pending_hod',_utf8mb4'approved',_utf8mb4'rejected')))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `semester_pdf_event` (
  `id` int NOT NULL AUTO_INCREMENT,
  `sheet_id` int NOT NULL,
  `class_folder_id` int DEFAULT NULL,
  `advisor_id` int DEFAULT NULL,
  `action` varchar(12) NOT NULL,
  `occurred_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `class_folder_id` (`class_folder_id`),
  KEY `advisor_id` (`advisor_id`),
  KEY `ix_semester_pdf_event_sheet_id` (`sheet_id`),
  CONSTRAINT `semester_pdf_event_ibfk_1` FOREIGN KEY (`sheet_id`) REFERENCES `semester_sheet` (`id`),
  CONSTRAINT `semester_pdf_event_ibfk_2` FOREIGN KEY (`class_folder_id`) REFERENCES `class_folder` (`id`),
  CONSTRAINT `semester_pdf_event_ibfk_3` FOREIGN KEY (`advisor_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `ck_semester_pdf_event_action` CHECK ((((`action` in (_utf8mb4'enable',_utf8mb4'disable')) and (`advisor_id` is not null) and (`class_folder_id` is not null)) or ((`action` = _utf8mb4'download') and (`advisor_id` is null) and (`class_folder_id` is null))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `student_registration` (
  `student_id` int NOT NULL,
  `college_email` varchar(254) NOT NULL,
  `enrollment_id` int DEFAULT NULL,
  `invitation_digest` varchar(64) DEFAULT NULL,
  `expires_at` datetime DEFAULT NULL,
  `consumed_at` datetime DEFAULT NULL,
  `revoked_at` datetime DEFAULT NULL,
  PRIMARY KEY (`student_id`),
  UNIQUE KEY `college_email` (`college_email`),
  UNIQUE KEY `invitation_digest` (`invitation_digest`),
  KEY `enrollment_id` (`enrollment_id`),
  CONSTRAINT `student_registration_ibfk_1` FOREIGN KEY (`student_id`) REFERENCES `student` (`id`),
  CONSTRAINT `student_registration_ibfk_2` FOREIGN KEY (`enrollment_id`) REFERENCES `class_enrollment` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `advisor_intake` (
  `application_id` int NOT NULL,
  `advisor_id` int NOT NULL,
  `informed` tinyint(1) NOT NULL,
  `recorded_at` datetime NOT NULL,
  PRIMARY KEY (`application_id`),
  KEY `fk_v2_advisor_intake_advisor` (`advisor_id`),
  CONSTRAINT `fk_v2_advisor_intake_advisor` FOREIGN KEY (`advisor_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `fk_v2_advisor_intake_application` FOREIGN KEY (`application_id`) REFERENCES `application` (`id`),
  CONSTRAINT `ck_v2_advisor_intake_informed` CHECK ((`informed` in (0,1)))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `approval_decision` (
  `id` int NOT NULL AUTO_INCREMENT,
  `application_id` int NOT NULL,
  `stage` varchar(8) NOT NULL,
  `reviewer_id` int NOT NULL,
  `decision` varchar(8) NOT NULL,
  `previous_status` varchar(24) NOT NULL,
  `resulting_status` varchar(24) NOT NULL,
  `remarks` varchar(1000) DEFAULT NULL,
  `decided_at` datetime NOT NULL,
  `signature_version_id` int DEFAULT NULL,
  `legacy_unsigned` tinyint NOT NULL DEFAULT 0,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_approval_decision_application_stage` (`application_id`,`stage`),
  KEY `ix_approval_decision_reviewer_id` (`reviewer_id`),
  KEY `ix_approval_decision_signature_owner` (`signature_version_id`,`reviewer_id`),
  CONSTRAINT `approval_decision_ibfk_1` FOREIGN KEY (`application_id`) REFERENCES `application` (`id`),
  CONSTRAINT `approval_decision_ibfk_2` FOREIGN KEY (`reviewer_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `fk_approval_decision_signature_owner` FOREIGN KEY (`signature_version_id`, `reviewer_id`) REFERENCES `signature_version` (`id`, `reviewer_id`),
  CONSTRAINT `ck_approval_decision_choice` CHECK ((`decision` in (_utf8mb4'approve',_utf8mb4'reject'))),
  CONSTRAINT `ck_approval_decision_rejection` CHECK (((`decision` <> _utf8mb4'reject') or ((`resulting_status` = _utf8mb4'rejected') and (`remarks` is not null) and (length(trim(`remarks`)) > 0)))),
  CONSTRAINT `ck_approval_decision_signature` CHECK (((`decision` = _utf8mb4'approve') or (`signature_version_id` is null))),
  CONSTRAINT `ck_approval_decision_transition` CHECK ((((`stage` = _utf8mb4'mentor') and (`previous_status` = _utf8mb4'pending_mentor') and ((`decision` = _utf8mb4'reject') or (`resulting_status` = _utf8mb4'pending_advisor'))) or ((`stage` = _utf8mb4'advisor') and (`previous_status` = _utf8mb4'pending_advisor') and ((`decision` = _utf8mb4'reject') or (`resulting_status` = _utf8mb4'pending_hod'))) or ((`stage` = _utf8mb4'hod') and (`previous_status` = _utf8mb4'pending_hod') and ((`decision` = _utf8mb4'reject') or (`resulting_status` = _utf8mb4'approved'))))),
  CONSTRAINT `ck_approval_signature_required` CHECK (((`legacy_unsigned`=1 AND `decision`='approve' AND `signature_version_id` IS NULL) OR (`legacy_unsigned`=0 AND (`decision`<>'approve' OR `signature_version_id` IS NOT NULL))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `fine` (
  `id` int NOT NULL AUTO_INCREMENT,
  `application_id` int NOT NULL,
  `stage` varchar(8) NOT NULL,
  `reviewer_id` int NOT NULL,
  `amount` decimal(10,2) NOT NULL,
  `reason` varchar(1000) NOT NULL,
  `assigned_at` datetime NOT NULL,
  `status` varchar(24) NOT NULL DEFAULT 'outstanding',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uq_fine_application_stage` (`application_id`,`stage`),
  KEY `ix_fine_reviewer_id` (`reviewer_id`),
  KEY `ix_fine_status` (`status`),
  CONSTRAINT `fine_ibfk_1` FOREIGN KEY (`application_id`) REFERENCES `application` (`id`),
  CONSTRAINT `fine_ibfk_2` FOREIGN KEY (`reviewer_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `ck_fine_amount` CHECK ((`amount` > 0)),
  CONSTRAINT `ck_fine_reason` CHECK ((length(trim(`reason`)) > 0)),
  CONSTRAINT `ck_fine_stage` CHECK ((`stage` in (_utf8mb4'mentor',_utf8mb4'advisor'))),
  CONSTRAINT `ck_fine_status` CHECK ((`status` in (_utf8mb4'outstanding',_utf8mb4'pending_verification',_utf8mb4'verified')))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `hod_assignment_resolution` (
  `application_id` int NOT NULL,
  `department_id` int NOT NULL,
  `reviewer_id` int NOT NULL,
  `reason` varchar(1000) NOT NULL,
  `resolved_at` datetime NOT NULL,
  PRIMARY KEY (`application_id`),
  KEY `department_id` (`department_id`),
  KEY `reviewer_id` (`reviewer_id`),
  CONSTRAINT `hod_assignment_resolution_ibfk_1` FOREIGN KEY (`application_id`) REFERENCES `application` (`id`),
  CONSTRAINT `hod_assignment_resolution_ibfk_2` FOREIGN KEY (`department_id`) REFERENCES `department` (`id`),
  CONSTRAINT `hod_assignment_resolution_ibfk_3` FOREIGN KEY (`reviewer_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `ck_hod_resolution_reason` CHECK ((length(trim(`reason`)) > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `notification` (
  `id` int NOT NULL AUTO_INCREMENT,
  `account_id` int NOT NULL,
  `kind` varchar(32) NOT NULL,
  `application_id` int DEFAULT NULL,
  `stage` varchar(10) DEFAULT NULL,
  `created_at` datetime NOT NULL,
  `read_at` datetime DEFAULT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_notification_inbox` (`account_id`,`read_at`,`id`),
  KEY `ix_notification_application_id` (`application_id`),
  CONSTRAINT `notification_ibfk_1` FOREIGN KEY (`account_id`) REFERENCES `account` (`id`),
  CONSTRAINT `notification_ibfk_2` FOREIGN KEY (`application_id`) REFERENCES `application` (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `payment_declaration` (
  `id` int NOT NULL AUTO_INCREMENT,
  `fine_id` int NOT NULL,
  `method` varchar(16) NOT NULL,
  `reference` varchar(120) DEFAULT NULL,
  `payment_date` date NOT NULL,
  `remarks` varchar(1000) DEFAULT NULL,
  `recorded_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  KEY `ix_payment_declaration_fine_id` (`fine_id`),
  CONSTRAINT `payment_declaration_ibfk_1` FOREIGN KEY (`fine_id`) REFERENCES `fine` (`id`),
  CONSTRAINT `ck_payment_declaration_method` CHECK ((`method` in (_utf8mb4'cash',_utf8mb4'bank_transfer',_utf8mb4'other'))),
  CONSTRAINT `ck_payment_declaration_reference` CHECK (((`method` <> _utf8mb4'bank_transfer') or ((`reference` is not null) and (length(trim(`reference`)) > 0))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS `payment_verification` (
  `id` int NOT NULL AUTO_INCREMENT,
  `declaration_id` int NOT NULL,
  `reviewer_id` int NOT NULL,
  `decision` varchar(8) NOT NULL,
  `reason` varchar(1000) DEFAULT NULL,
  `decided_at` datetime NOT NULL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `declaration_id` (`declaration_id`),
  KEY `ix_payment_verification_reviewer_id` (`reviewer_id`),
  CONSTRAINT `payment_verification_ibfk_1` FOREIGN KEY (`declaration_id`) REFERENCES `payment_declaration` (`id`),
  CONSTRAINT `payment_verification_ibfk_2` FOREIGN KEY (`reviewer_id`) REFERENCES `faculty` (`id`),
  CONSTRAINT `ck_payment_verification_decision` CHECK ((`decision` in (_utf8mb4'verified',_utf8mb4'rejected'))),
  CONSTRAINT `ck_payment_verification_reason` CHECK (((`decision` <> _utf8mb4'rejected') or ((`reason` is not null) and (length(trim(`reason`)) > 0))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
