-- phpMyAdmin SQL Dump
-- version 5.2.3
-- https://www.phpmyadmin.net/
--
-- Host: 127.0.0.1
-- Generation Time: Dec 02, 2026 at 04:07 AM
-- Server version: 10.11.19-MariaDB
-- PHP Version: 8.3.37

SET SQL_MODE = "NO_AUTO_VALUE_ON_ZERO";
START TRANSACTION;
SET time_zone = "+00:00";


/*!40101 SET @OLD_CHARACTER_SET_CLIENT=@@CHARACTER_SET_CLIENT */;
/*!40101 SET @OLD_CHARACTER_SET_RESULTS=@@CHARACTER_SET_RESULTS */;
/*!40101 SET @OLD_COLLATION_CONNECTION=@@COLLATION_CONNECTION */;
/*!40101 SET NAMES utf8mb4 */;

--
-- Database: `farm_shop_db`
--

-- --------------------------------------------------------

--
-- Table structure for table `farms`
--

CREATE TABLE `farms` (
  `id` int(5) NOT NULL COMMENT 'รหัสอ้างอิงสวน (1–5)',
  `farm_name` varchar(100) NOT NULL COMMENT 'ชื่อสวนเกษตรกร',
  `veg_name` varchar(100) NOT NULL COMMENT 'ชนิดผัก',
  `price` int(11) NOT NULL COMMENT 'ราคาต่อกิโลกรัม',
  `stock` int(11) NOT NULL COMMENT 'จำนวนสต๊อกคงเหลือ'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

--
-- Dumping data for table `farms`
--

INSERT INTO `farms` (`id`, `farm_name`, `veg_name`, `price`, `stock`) VALUES
(1, 'สวนลุงสมชาย (เชียงใหม่)', 'ผักกาดขาว', 25, 50),
(2, 'ไร่ป้าศรี (นครปฐม)', 'คะน้าฮ่องกง', 30, 40),
(3, 'ฟาร์มออร์แกนิก (ราชบุรี)', 'ผักสลัดกรีนโอ๊ค', 45, 30),
(4, 'สวนเกษตรพอเพียง (เพชรบูรณ์)', 'กะหล่ำปลี', 20, 60),
(5, 'วิสาหกิจชุมชน (สิงห์บุรี)', 'ผักบุ้งจีน', 15, 80);

-- --------------------------------------------------------

--
-- Table structure for table `orders`
--

CREATE TABLE `users` (
  `id` int(11) NOT NULL AUTO_INCREMENT COMMENT 'รหัสผู้ใช้',
  `username` varchar(50) NOT NULL COMMENT 'ชื่อผู้ใช้ (admin หรือเบอร์โทรลูกค้า)',
  `name` varchar(100) NOT NULL COMMENT 'ชื่อ-นามสกุล',
  `phone` varchar(30) DEFAULT NULL COMMENT 'เบอร์โทรศัพท์',
  `address` text DEFAULT NULL COMMENT 'ที่อยู่จัดส่ง',
  `password_hash` varchar(255) NOT NULL COMMENT 'รหัสผ่านแบบเข้ารหัส',
  `role` enum('admin','customer') NOT NULL DEFAULT 'customer' COMMENT 'สิทธิ์การใช้งาน',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp() COMMENT 'วันที่สมัคร',
  PRIMARY KEY (`id`),
  UNIQUE KEY `username` (`username`),
  UNIQUE KEY `phone` (`phone`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- --------------------------------------------------------

--
-- Table structure for table `daily_shifts`
--

CREATE TABLE `daily_shifts` (
  `id` int(11) NOT NULL AUTO_INCREMENT COMMENT 'รหัสรอบการขาย',
  `opening_amount` int(11) NOT NULL DEFAULT 0 COMMENT 'ยอดเงินตั้งต้นตอนเปิดรอบ',
  `sales_amount` int(11) NOT NULL DEFAULT 0 COMMENT 'ยอดขายรวมในระบบของรอบนี้',
  `closing_reported_amount` int(11) DEFAULT NULL COMMENT 'ยอดขาย/ยอดเงินที่กรอกตอนปิดรอบ',
  `status` enum('OPEN','CLOSED') NOT NULL DEFAULT 'OPEN' COMMENT 'สถานะรอบการขาย',
  `opened_at` timestamp NOT NULL DEFAULT current_timestamp() COMMENT 'เวลาเปิดรอบ',
  `closed_at` timestamp NULL DEFAULT NULL COMMENT 'เวลาปิดรอบ',
  PRIMARY KEY (`id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- --------------------------------------------------------

--
-- Table structure for table `orders`
--

CREATE TABLE `orders` (
  `id` int(11) NOT NULL COMMENT 'รหัสคำสั่งซื้อ',
  `receipt_code` varchar(30) DEFAULT NULL COMMENT 'รหัสใบเสร็จ (รวมรายการสั่งซื้อในครั้งเดียว)',
  `shift_id` int(11) DEFAULT NULL COMMENT 'รหัสรอบการขาย (กะรายวัน)',
  `user_id` int(11) DEFAULT NULL COMMENT 'รหัสสมาชิกผู้สั่งซื้อ',
  `farm_id` int(11) NOT NULL COMMENT 'อ้างอิงรหัสสวนที่ถูกซื้อ',
  `quantity` int(11) NOT NULL COMMENT 'จำนวนกิโลกรัมที่สั่งซื้อ',
  `total_price` int(11) NOT NULL COMMENT 'ยอดเงินของรายการนี้(ราคา × จำนวน)',
  `customer_name` varchar(100) DEFAULT NULL COMMENT 'ชื่อผู้สั่งซื้อ',
  `customer_phone` varchar(30) DEFAULT NULL COMMENT 'เบอร์โทรศัพท์ผู้สั่งซื้อ',
  `created_at` timestamp NOT NULL DEFAULT current_timestamp() COMMENT 'วันเวลาที่สั่งซื้อ'
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

--
-- Indexes for dumped tables
--

--
-- Indexes for table `farms`
--
ALTER TABLE `farms`
  ADD PRIMARY KEY (`id`);

--
-- Indexes for table `orders`
--
ALTER TABLE `orders`
  ADD PRIMARY KEY (`id`),
  ADD KEY `farm_id` (`farm_id`);

--
-- AUTO_INCREMENT for dumped tables
--

--
-- AUTO_INCREMENT for table `farms`
--
ALTER TABLE `farms`
  MODIFY `id` int(5) NOT NULL AUTO_INCREMENT COMMENT 'รหัสอ้างอิงสวน (1–5)', AUTO_INCREMENT=6;

--
-- AUTO_INCREMENT for table `orders`
--
ALTER TABLE `orders`
  MODIFY `id` int(11) NOT NULL AUTO_INCREMENT COMMENT 'รหัสคำสั่งซื้อ';

--
-- Constraints for dumped tables
--

--
-- Constraints for table `orders`
--
ALTER TABLE `orders`
  ADD CONSTRAINT `orders_ibfk_1` FOREIGN KEY (`farm_id`) REFERENCES `farms` (`id`);
COMMIT;

/*!40101 SET CHARACTER_SET_CLIENT=@OLD_CHARACTER_SET_CLIENT */;
/*!40101 SET CHARACTER_SET_RESULTS=@OLD_CHARACTER_SET_RESULTS */;
/*!40101 SET COLLATION_CONNECTION=@OLD_COLLATION_CONNECTION */;
