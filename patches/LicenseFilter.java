/*
 * -GE CONFIDENTIAL-
 *
 * Copyright (c) 2012-2025, GE Healthcare
 * All Rights Reserved
 *
 * This unpublished material is proprietary to GE HealthCare. The methods and
 * techniques described herein are considered trade secrets and/or
 * confidential. Reproduction or distribution, in whole or in part, is
 * forbidden except by express written permission of GE HealthCare.
 * GE is a trademark of General Electric Company used under trademark license.
 */

package com.serphydose.filter;

import java.io.IOException;

import jakarta.ejb.EJB;
import jakarta.inject.Inject;
import jakarta.servlet.Filter;
import jakarta.servlet.FilterChain;
import jakarta.servlet.FilterConfig;
import jakarta.servlet.ServletException;
import jakarta.servlet.ServletRequest;
import jakarta.servlet.ServletResponse;

import org.apache.commons.lang3.StringUtils;

import com.serphydose.serphycommons.licensemanager.session.impl.LicenseManagerDAO;
import com.serphydose.serphycommons.session.impl.SystemEnvironmentService;

/**
 * This filter redirect the user if he is not an administrator and not logged in.
 *
 * @version 1.0
 * @since 1.0
 * @author nico
 */
public class LicenseFilter implements  Filter ,  java.io.Serializable  {

	private FilterConfig filterConfig;

	@EJB
	private LicenseManagerDAO lmDAO;

	@Inject
	private SystemEnvironmentService systemEnvironmentService;

	@Override
	public void init(FilterConfig filterConfig) throws ServletException {
		this.filterConfig = filterConfig;
	}

	@Override
	public void doFilter(ServletRequest request, ServletResponse response, FilterChain chain) throws IOException, ServletException {
		//if (lmDAO.isCoreLicensed()) {
		//	if(StringUtils.isNotBlank(systemEnvironmentService.getSerialNumber())){
				// We have an active license and serial Number!
				chain.doFilter(request, response);
			//}else{
			//	request.getRequestDispatcher("/errors/noSerialNumber.xhtml").forward(request,response);
			//}
		//} else {
			//request.getRequestDispatcher("/notlicensed.xhtml").forward(request, response);
		//}
	}

	// todo SD-16501: fix empty method
	@Override
	public void destroy() {
	}
}
