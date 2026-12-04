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

package com.serphydose.services;

import java.io.File;
import java.lang.management.ManagementFactory;
import java.net.InetAddress;
import java.net.UnknownHostException;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Map;

import javax.management.AttributeNotFoundException;
import javax.management.InstanceNotFoundException;
import javax.management.MBeanException;
import javax.management.MalformedObjectNameException;
import javax.management.ObjectName;
import javax.management.ReflectionException;

import org.opensaml.saml.saml2.encryption.Decrypter;
import org.pac4j.core.authorization.generator.AuthorizationGenerator;
import org.pac4j.core.client.Clients;
import org.pac4j.core.config.Config;
import org.pac4j.core.config.ConfigFactory;
import org.pac4j.core.logout.handler.SessionLogoutHandler;
import org.pac4j.core.profile.definition.CommonProfileDefinition;
import org.pac4j.core.util.Pac4jConstants;
import org.pac4j.saml.client.SAML2Client;
import org.pac4j.saml.config.SAML2Configuration;
import org.pac4j.saml.credentials.authenticator.SAML2Authenticator;
import org.pac4j.saml.crypto.ExplicitSignatureTrustEngineProvider;
import org.pac4j.saml.crypto.KeyStoreDecryptionProvider;
import org.pac4j.saml.crypto.SAML2SignatureTrustEngineProvider;
import org.pac4j.saml.logout.impl.SAML2LogoutValidator;
import org.pac4j.saml.metadata.SAML2IdentityProviderMetadataResolver;
import org.pac4j.saml.metadata.SAML2MetadataResolver;
import org.pac4j.saml.profile.SAML2Profile;
import org.pac4j.saml.profile.api.SAML2ResponseValidator;
import org.pac4j.saml.replay.InMemoryReplayCacheProvider;
import org.pac4j.saml.replay.ReplayCacheProvider;
import org.pac4j.saml.sso.impl.SAML2AuthnResponseValidator;

import com.ge.health.service.dose.log.data.Code;
import com.ge.health.services.dose.dosewatch.model.sso.SsoConfigurationBo;
import com.serphydose.core.services.sso.SsoConstants;
import com.serphydose.core.services.sso.SsoFunctionalCodes;
import com.serphydose.filter.SsoSecurityFilter;
import com.serphydose.filter.SsoSecurityLogic;

import lombok.CustomLog;

/**
 * SSO Configuration Builder. Used to build a configuration for SSO SAML2 authentication
 *
 * @author <a href="mailto:Elias.BENDAHO@ge.com">Elias BENDAHO</a> (503147636)
 */
@CustomLog
public final class SsoConfigurationBuilder implements ConfigFactory {

	public SsoConfigurationBuilder() {
	}

	/**
	 * Builds a configuration in which we declare the saml2 clients
	 *
	 * @param parameters Sso Configuration retrieved from DB
	 * @return Pac4j Configuration
	 */
	@Override
	public Config build(Object... parameters) {
		SsoConfigurationBo configuration = SsoSecurityFilter.SSO_CONFIGURATION_BO;
		LOGGER.debug("building SSO Security configuration...");
		Clients clients;
		switch (configuration.getServerCommunicationProtocol()) {
			case HTTP_ONLY:
				clients = new Clients(buildSaml2Client(SsoConstants.HTTP, configuration));
				break;
			case HTTPS_ONLY:
				clients = new Clients(buildSaml2Client(SsoConstants.HTTPS, configuration));
				break;
			case HTTP_AND_HTTPS:
				clients = new Clients(buildSaml2Client(SsoConstants.HTTP, configuration),
						buildSaml2Client(SsoConstants.HTTPS, configuration));
				break;
			default:
				throw new IllegalStateException("Unexpected value: " + configuration.getServerCommunicationProtocol());
		}

		LOGGER.debug("Clients = {}", clients);
		Config config = new Config(clients);
		config.setSecurityLogic(new SsoSecurityLogic());
		return config;
	}


    /**
     * Builds saml2 clients
     *
     * @param serverComProtocol Server communication protocol, Http or Https
     * @param configuration     Sso Configuration retrieved from DB
     * @return Client to authenticate and logout users with a SAML2 Identity Provider
     */
   private static SAML2Client buildSaml2Client(String serverComProtocol, SsoConfigurationBo configuration) {
        final SAML2Configuration saml2Conf = buildSaml2Conf(configuration, serverComProtocol);
        final SAML2Client client = new SAML2Client(saml2Conf);
        String clientName = (SsoConstants.HTTP.equals(serverComProtocol) ? configuration.getHttpSaml2ClientName()
                : configuration.getHttpsSaml2ClientName());
        client.setName(clientName);
        client.setAuthenticator(buildAuthenticator(configuration, saml2Conf));
        client.setAuthorizationGenerator(buildAuthorizationGenerator(configuration));
        client.setCallbackUrl(buildCallbackUrl(serverComProtocol));
        LOGGER.debug("SAML2Client = {}", client);
        return client;
    }

	/**
	 * Builds callback url
	 *
	 * @param serverComProtocol
	 *            Server communication protocol, Http or Https
	 * @return String containing the callback url
	 */
	private static String buildCallbackUrl(String serverComProtocol) {
		String port = SsoConstants.HTTP.equals(serverComProtocol) ? findPort(SsoConstants.HTTP_OBJECT_NAME)
				: findPort(SsoConstants.HTTPS_OBJECT_NAME);

		String ip = "";
		try {
			ip = InetAddress.getLocalHost().getHostAddress();
		} catch (UnknownHostException e) {
			LOGGER.error(new Code(SsoFunctionalCodes.DW_SSO_E113.getCode()), SsoFunctionalCodes.DW_SSO_E113.getMessage(), e);
		}

		StringBuilder callbackUrl = new StringBuilder();
		callbackUrl.append(serverComProtocol).append(SsoConstants.COLON_AND_TWO_SLASHES).append(ip).append(SsoConstants.COLON)
				.append(port)
				.append(SsoConstants.SLASH).append(SsoConstants.DOSE_WATCH_CONTEXT)
				.append(SsoConstants.SLASH).append(SsoConstants.CALLBACK_PATH);
		LOGGER.debug("callbackUrl = {}", callbackUrl);
		return callbackUrl.toString();
	}

    /**
     * Builds Authorization Generator
     *
     * @param configuration Sso Configuration retrieved from DB
     * @return AuthorizationGenerator which generates authorization roles and permissions for SSO user
     */
    private static AuthorizationGenerator buildAuthorizationGenerator(SsoConfigurationBo configuration) {
        return (ctx, profile) -> {
            Object obj = profile.getAttribute(configuration.getSsoProfileKey());
            if (obj instanceof Collection collection) {
                profile.addRoles(new HashSet<String>(collection));
            } else {
                profile.addRoles(new HashSet<>());
            }
            return java.util.Optional.of(profile);
        };
    }

    /**
     * Builds authenticator for SAML2
     *
     * @param configuration Sso Configuration retrieved from DB
     * @param saml2Conf     SAML2 configuration
     * @return SAML2Authenticator authenticator for SAML2
     */
    private static SAML2Authenticator buildAuthenticator(SsoConfigurationBo configuration, SAML2Configuration saml2Conf) {
        Map<String, String> mappedAttributes = new HashMap<>();
        mappedAttributes.put(configuration.getSsoUsernameKey(), Pac4jConstants.USERNAME);
        mappedAttributes.put(configuration.getSsoFirstNameKey(), CommonProfileDefinition.FIRST_NAME);
        mappedAttributes.put(configuration.getSsoLastNameKey(), CommonProfileDefinition.FAMILY_NAME);
        mappedAttributes.put(configuration.getSsoEmailKey(), CommonProfileDefinition.EMAIL);
        SAML2ResponseValidator responseValidator = getSAMLResponseValidator(saml2Conf);
        SAML2LogoutValidator logoutValidator = getSAMLLogoutResponseValidator(saml2Conf);

        SAML2Authenticator saml2Authenticator =
				new SAML2Authenticator(responseValidator, logoutValidator, saml2Conf.getAttributeAsId(), mappedAttributes);
        saml2Authenticator.setProfileDefinition(new CommonProfileDefinition(x -> new SAML2Profile(true)));
        return saml2Authenticator;
    }

    static SAML2ResponseValidator getSAMLResponseValidator(SAML2Configuration saml2Conf) {
        //TODO
        SAML2ResponseValidator responseValidator =
               new SAML2AuthnResponseValidator(
                        getSignatureTrustEngineProvider(saml2Conf),
                        getDecrypter(saml2Conf),
                        replayCache(), saml2Conf,null);
        responseValidator.setAcceptedSkew(saml2Conf.getAcceptedSkew());
        return responseValidator;
    }

    static SAML2LogoutValidator getSAMLLogoutResponseValidator(SAML2Configuration saml2Conf) {
        SAML2LogoutValidator logoutValidator = new SAML2LogoutValidator(getSignatureTrustEngineProvider(saml2Conf),
                getDecrypter(saml2Conf), findSessionLogoutHandler(saml2Conf),
                replayCache(), saml2Conf.getUriComparator());
        logoutValidator.setAcceptedSkew(saml2Conf.getAcceptedSkew());
        logoutValidator.setPartialLogoutTreatedAsSuccess(saml2Conf.isPartialLogoutTreatedAsSuccess());
        return logoutValidator;
    }

    static ReplayCacheProvider replayCache() {
        return new InMemoryReplayCacheProvider();
    }

    public static SessionLogoutHandler findSessionLogoutHandler(SAML2Configuration saml2Conf) {
        if (saml2Conf != null) {
            //TODO
            return null;
        }
        return null;
    }

    static Decrypter getDecrypter(SAML2Configuration saml2Conf) {
        return new KeyStoreDecryptionProvider(saml2Conf.getCredentialProvider()).build();
    }

    static SAML2SignatureTrustEngineProvider getSignatureTrustEngineProvider(SAML2Configuration saml2Conf) {
        // Build provider for digital signature validation and encryption
        SAML2SignatureTrustEngineProvider signatureTrustEngineProvider = new ExplicitSignatureTrustEngineProvider(
                saml2Conf.getIdentityProviderMetadataResolver(), new SAML2IdentityProviderMetadataResolver(saml2Conf));
        return signatureTrustEngineProvider;
    }

    /**
     * Builds Saml2Configuration needed to interact with an IdP
     *
     * @param configuration     configuration retrieved from DB
     * @param serverComProtocol Server communication protocol, Http or Https
     * @return the Saml2 Configuration
     */
    private static SAML2Configuration buildSaml2Conf(SsoConfigurationBo configuration, String serverComProtocol) {
        // NOTE (local-dev patch): resolved via jboss.server.config.dir instead of a
        // hardcoded absolute path, so this doesn't go stale again the next time the
        // devstation2 checkout moves (it previously pointed at a since-removed
        // C:\Users\250020392\project\Final\devstation2\... layout).
        SAML2Configuration saml2Configuration = new SAML2Configuration(
                System.getProperty("jboss.server.config.dir") + File.separator + "sso.keystore",
                configuration.getKeystorePassword(),
                configuration.getPrivateKeyPassword(),
                configuration.getIdpMetadataLocation());

        if (configuration.getMaxAuthenticationLifetimeInSeconds() != null) {
            saml2Configuration.setMaximumAuthenticationLifetime(configuration.getMaxAuthenticationLifetimeInSeconds());
        }
        saml2Configuration.setSpLogoutRequestSigned(configuration.isSpLogoutRequestSigned());
        saml2Configuration.setPostLogoutURL(SsoConstants.POST_LOGOUT_URL);
        saml2Configuration.setForceServiceProviderMetadataGeneration(true);
        saml2Configuration.setServiceProviderEntityId(
                SsoConstants.HTTP.equals(serverComProtocol) ? configuration.getHttpSpEntityId()
                        : configuration.getHttpsSpEntityId());

        String saml2ClientName = (SsoConstants.HTTP.equals(serverComProtocol) ? configuration.getHttpSaml2ClientName()
                : configuration.getHttpsSaml2ClientName());
        saml2Configuration
                .setServiceProviderMetadataPath(new File(saml2ClientName + SsoConstants.METADATA_XML_SUFFIX).getAbsolutePath());

        LOGGER.debug("SAML2Configuration = {}", saml2Configuration);
        return saml2Configuration;
    }

	/**
	 * Retrieves the configured port from standalone.xml
	 *
	 * @param objectName
	 *            The object Name needed to retrieve the Http or Https port
	 * @return String containing port value used by server for given protocol
	 */
	private static String findPort(String objectName) {
		try {
			return ManagementFactory.getPlatformMBeanServer().getAttribute(new ObjectName(objectName), SsoConstants.URL_PORT)
					.toString();
		} catch (MalformedObjectNameException | AttributeNotFoundException | MBeanException | ReflectionException
				| InstanceNotFoundException e) {
			LOGGER.error(new Code(SsoFunctionalCodes.DW_SSO_E114.getCode()), SsoFunctionalCodes.DW_SSO_E114.getMessage(), e);
			return "";
		}
	}


}
